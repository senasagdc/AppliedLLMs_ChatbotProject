"""Soru-cevap indeksi: data/qa.xlsx'teki SORULAR → e5 embedding → FAISS IndexFlatIP.

Hocanın akışındaki ilk adım: kullanıcının sorusu veri setindeki bir soruya eşik değeri veya üzerinde
benziyorsa o sorunun hazır cevabı döner, LLM çağrılmaz.

Kullanım:
    python src/qa_index.py                         # indeksi kur (index/qa.faiss + index/qa_meta.json)
    python src/qa_index.py --ask "Kaç dersten çekilebilirim?"

data/qa.xlsx sütunları: id, soru, cevap, kaynak, madde
    Aynı id'yi taşıyan satırlar aynı cevabın farklı soru ifadeleridir (cevapları birebir aynı olmalı).
    kaynak: config.json › sources id'si ("egitim", "ana"). İki belgeye dayanan cevapta ";" ile ayrılır ve
    madde de aynı sırayla ";" ile ayrılır:  kaynak "egitim; ana"  madde "41, 42, 43; 49, 50".
    Cevap metninde kaynak yazılmaz; çıktıda kaynak/madde sütunlarından gösterilir.

Yalnızca sorular embed edilir: kullanıcı sorusu soruyla karşılaştırılır (soru ↔ soru). İki taraf da
soru olduğu için ikisine de "query: " öneki konur (e5'in simetrik görevler için önerisi).

Skor = cosine benzerliği. Ayrıca "fark" (margin) döner: en iyi eşleşme ile EN İYİ FARKLI cevap grubu
arasındaki skor farkı. Aynı grubun ifadeleri birbirine çok benzediği için 2. sıradaki sonuçla değil,
başka bir cevaba ait en yakın soruyla karşılaştırılır.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime, timezone

import faiss
import numpy as np
from sentence_transformers import SentenceTransformer

from config import QA_FILE, QA_INDEX, QA_META, ConfigError, load_config, rel

COLUMNS = ("id", "soru", "cevap", "kaynak", "madde")


def normalize(text: str) -> str:
    """Embed etmeden önce metni sadeleştirir: "Ön lisans kaç yıl?" ile "ön lisans kaç yıl" aynı vektörü alır.
    Türkçe küçük harf (I→ı, İ→i; Python'un lower()'ı I'yı i yapar), noktalama silinir, boşluklar teke iner.
    Kesme işareti boşluksuz silinir ("Erasmus'ta" → "erasmusta"); diğer noktalama boşluğa döner."""
    text = text.replace("I", "ı").replace("İ", "i").lower()
    text = re.sub(r"['’`]", "", text)
    text = re.sub(r"[^\w\s]", " ", text)
    return " ".join(text.split())


def references(item: dict) -> list[tuple[str, str]]:
    """{"kaynak": "egitim; ana", "madde": "41, 42; 49"} → [("egitim", "41, 42"), ("ana", "49")]."""
    kaynak = [k.strip() for k in item["kaynak"].split(";")]
    madde = [m.strip() for m in item["madde"].split(";")]
    return list(zip(kaynak, madde)) if len(kaynak) == len(madde) else []


def read_qa(path=QA_FILE, source_ids: set[str] | None = None) -> list[dict]:
    """qa.xlsx → [{id, soru, cevap, kaynak, madde}]. Hatalı satırda ConfigError (satır numarasıyla).
    source_ids verilirse kaynak sütunundaki her değer bunlardan biri olmalı."""
    from openpyxl import load_workbook  # yalnızca indeks kurulurken gerekli

    if not path.exists():
        raise ConfigError(f"Bulunamadı: {rel(path)}")
    ws = load_workbook(path, read_only=True).worksheets[0]
    rows = ws.iter_rows(values_only=True)
    header = tuple(str(h).strip().lower() if h is not None else "" for h in next(rows))
    if header[:len(COLUMNS)] != COLUMNS:
        raise ConfigError(f"{rel(path)} başlıkları {COLUMNS} olmalı, bulunan: {header}")

    items, errors, seen, answers = [], [], {}, {}
    for n, row in enumerate(rows, start=2):
        values = ["" if v is None else str(v).strip() for v in row[:len(COLUMNS)]]
        if not any(values):
            continue  # boş satır
        item = dict(zip(COLUMNS, values))
        if missing := [c for c in COLUMNS if not item[c]]:
            errors.append(f"satır {n}: boş hücre ({', '.join(missing)})")
            continue
        key = item["soru"].casefold()
        if key in seen:
            errors.append(f"satır {n}: soru tekrar ediyor (ilk: satır {seen[key]})")
            continue
        seen[key] = n
        refs = references(item)
        if not refs:
            errors.append(f"satır {n}: kaynak ve madde sütunlarında ';' ile ayrılan parça sayısı farklı")
            continue
        if source_ids and (bad := [k for k, _ in refs if k not in source_ids]):
            errors.append(f"satır {n}: bilinmeyen kaynak {bad} (config.json › sources: {sorted(source_ids)})")
            continue
        if answers.setdefault(item["id"], item["cevap"]) != item["cevap"]:
            errors.append(f"satır {n}: '{item['id']}' grubunun cevabı diğer satırlarla aynı değil")
            continue
        items.append(item)
    if errors:
        raise ConfigError(f"{rel(path)} hatalı:\n  " + "\n  ".join(errors))
    if not items:
        raise ConfigError(f"{rel(path)} boş.")
    return items


class QARetriever:
    def __init__(self, cfg=None, model: SentenceTransformer | None = None):
        cfg = cfg or load_config()
        if not QA_META.exists() or not QA_INDEX.exists():
            raise ConfigError(f"Soru-cevap indeksi yok ({rel(QA_INDEX)}). Önce: python src/qa_index.py")
        meta = json.loads(QA_META.read_text(encoding="utf-8"))
        model_name = cfg.get("embedding.model")
        if meta["embedding"]["model"] != model_name:
            raise ConfigError(f"Soru-cevap indeksi '{meta['embedding']['model']}' ile kurulmuş, config.json "
                              f"'{model_name}' diyor. Yeniden kur: python src/qa_index.py")
        if QA_FILE.exists() and QA_FILE.stat().st_mtime > QA_INDEX.stat().st_mtime:
            print(f"Uyarı: {rel(QA_FILE)} indeksten sonra değişmiş. Yeniden kur: python src/qa_index.py",
                  file=sys.stderr)
        self.items = meta["items"]
        self.index = faiss.read_index(str(QA_INDEX))
        if self.index.ntotal != len(self.items):
            raise ConfigError(f"{rel(QA_INDEX)}'te {self.index.ntotal} vektör, meta'da {len(self.items)} soru var. "
                              "Yeniden kur: python src/qa_index.py")
        self.query_prefix = meta["embedding"]["queryPrefix"]
        self.model = model or SentenceTransformer(model_name)

    def embed(self, questions: list[str]) -> np.ndarray:
        return self.model.encode([self.query_prefix + normalize(q) for q in questions], normalize_embeddings=True,
                                 convert_to_numpy=True).astype(np.float32)

    def rank_all(self, questions: list[str]) -> tuple[np.ndarray, np.ndarray]:
        """Her soru için TÜM veri seti sorularını sıralar → (skorlar, indeksler)."""
        return self.index.search(self.embed(questions), self.index.ntotal)

    def best(self, scores: np.ndarray, order: np.ndarray, skip: int | None = None) -> dict:
        """Sıralanmış tek satırdan en iyi eşleşme + başka cevap grubuna olan fark. skip: dışarıda tutulacak satır."""
        pairs = [(float(s), int(i)) for s, i in zip(scores, order) if i != skip]
        top_score, top_i = pairs[0]
        top = self.items[top_i]
        other = next((s for s, i in pairs if self.items[i]["id"] != top["id"]), 0.0)
        return {"score": top_score, "margin": top_score - other, **top}

    def match(self, question: str) -> dict:
        """→ {"score", "margin", "id", "soru", "cevap", "kaynak", "madde"} (en yakın veri seti sorusu)."""
        scores, order = self.rank_all([question])
        return self.best(scores[0], order[0])


def build() -> int:
    try:
        cfg = load_config()
        model_name = cfg.get("embedding.model")
        prefix = cfg.get("embedding.queryPrefix")
        items = read_qa(source_ids={s["id"] for s in cfg.get("sources")})
    except ConfigError as e:
        print(f"Hata: {e}", file=sys.stderr)
        return 1
    groups = len({it["id"] for it in items})
    print(f"Model: {model_name} | {len(items)} soru, {groups} cevap grubu ({rel(QA_FILE)})")
    model = SentenceTransformer(model_name)
    vectors = model.encode([prefix + normalize(it["soru"]) for it in items], normalize_embeddings=True,
                           convert_to_numpy=True, show_progress_bar=False).astype(np.float32)
    norms = np.linalg.norm(vectors, axis=1)
    if vectors.shape[0] != len(items) or not np.isfinite(vectors).all() or np.abs(norms - 1).max() > 1e-3:
        print("Hata: vektörler geçersiz (sayı, NaN veya norm), dosyalar yazılmadı.", file=sys.stderr)
        return 2

    index = faiss.IndexFlatIP(vectors.shape[1])
    index.add(vectors)
    QA_INDEX.parent.mkdir(exist_ok=True)
    faiss.write_index(index, str(QA_INDEX))
    meta = {
        "createdAt": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "source": rel(QA_FILE),
        "embedding": {"model": model_name, "dimensions": int(vectors.shape[1]), "normalized": True,
                      "queryPrefix": prefix, "embedded": "normalize(soru)"},
        "items": items,  # sıra önemli: FAISS vektörü i → items[i]
    }
    QA_META.write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
    for f in (QA_INDEX, QA_META):
        print(f"→ {rel(f)} ({f.stat().st_size / 1e6:.2f} MB)")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="Soru-cevap indeksini kur veya sorgula.")
    ap.add_argument("--ask", metavar="SORU", help="indeksi kurmak yerine en yakın veri seti sorusunu göster")
    args = ap.parse_args()
    if not args.ask:
        return build()
    try:
        r = QARetriever()
    except ConfigError as e:
        print(f"Hata: {e}", file=sys.stderr)
        return 1
    m = r.match(args.ask)
    print(f"Soru:     {args.ask}\nEn yakın: {m['soru']}  [{m['id']}, {m['kaynak']} › madde {m['madde']}]")
    print(f"Skor:     {m['score']:.4f}  (başka cevaba fark {m['margin']:.4f})\nCevap:    {m['cevap']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
