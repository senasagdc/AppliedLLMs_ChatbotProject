"""index/chunks.json → multilingual-e5 embedding → FAISS IndexFlatIP

Kullanım:
    python src/embed.py

Çıktılar (index/):
    chunks.faiss       vektörler (FAISS IndexFlatIP). Vektör i = chunks_meta.json › chunks[i]
    chunks_meta.json   chunk metinleri + metadata + embedding ayarları

Neden IndexFlatIP: soruyu bütün vektörlerle karşılaştırır (kesin arama, ayar gerektirmez).
Vektörler normalize edildiği için iç çarpım = cosine benzerliği. ~100 vektörde yaklaşık arama
(HNSW, IVF) hız kazandırmaz, yalnızca sonuç kaçırma riski getirir.

E5 modelleri önek ister: chunk'lara "passage: ", sorulara "query: " (config.json › embedding).

Kaydetmeden önce doğrular; biri başarısızsa hiçbir dosya yazılmaz:
  - chunks.json gerçek tokenizer'la ve bu modelle üretilmiş (--approx değil), ayarlar güncel
  - önek + özel tokenlar dahil hiçbir chunk modelin token sınırını aşmıyor (aşan sessizce kesilirdi)
  - vektör sayısı = chunk sayısı, NaN yok, her vektörün normu 1
  - diskten geri okunan FAISS indeksinin ilk topK sonucu, numpy ile yapılan kesin aramayla aynı
"""

from __future__ import annotations

import json
import sys
import time
from datetime import datetime, timezone

import faiss
import numpy as np
from sentence_transformers import SentenceTransformer

from config import CHUNKS_FILE, CHUNKS_INDEX, CHUNKS_META, ConfigError, load_config, rel

SCHEMA_VERSION = 1
NORM_TOLERANCE = 1e-3


def check_chunks(cfg, data: dict, model_name: str) -> str | None:
    """chunks.json bu model ve güncel ayarlarla üretilmemişse nedenini döndürür."""
    stored = data.get("chunking", {})
    if stored.get("tokenizer") == "approx":
        return "chunks.json --approx (yaklaşık token) ile üretilmiş."
    if stored.get("tokenizer") != model_name:
        return f"chunks.json '{stored.get('tokenizer')}' tokenizer'ıyla üretilmiş, embedding modeli '{model_name}'."
    current = cfg.get("chunking")
    changed = [k for k in current if stored.get(k) != current[k]]
    if changed:
        return f"chunking ayarları değişmiş ({', '.join(changed)})."
    return None


def search_matches_exact(index: faiss.Index, vectors: np.ndarray, k: int) -> float:
    """Her chunk vektörünü soru gibi kullanır; FAISS'in ilk k sonucunu numpy kesin aramasıyla karşılaştırır."""
    _, labels = index.search(vectors, k)
    exact = np.argsort(-(vectors @ vectors.T), axis=1)[:, :k]
    hits = sum(len(set(a) & set(b)) for a, b in zip(labels, exact))
    return hits / (len(vectors) * k)


def main() -> int:
    try:
        cfg = load_config()
        model_name = cfg.get("embedding.model")
        passage_prefix = cfg.get("embedding.passagePrefix")
        batch_size = int(cfg.get("embedding.batchSize", 16))
        top_k = int(cfg.get("retrieval.topK"))
        if not CHUNKS_FILE.exists():
            raise ConfigError(f"Bulunamadı: {rel(CHUNKS_FILE)}. Önce: python src/chunk.py")
        data = json.loads(CHUNKS_FILE.read_text(encoding="utf-8"))
        chunks = data["chunks"]
        if not chunks:
            raise ConfigError("chunks.json boş.")
        if reason := check_chunks(cfg, data, model_name):
            raise ConfigError(f"{reason} Önce chunking'i yeniden çalıştır: python src/chunk.py")
        print(f"Model: {model_name} | {len(chunks)} chunk")
        model = SentenceTransformer(model_name)
        texts = [passage_prefix + c["text"] for c in chunks]
        token_counts = [len(model.tokenizer.encode(t, add_special_tokens=True)) for t in texts]
        token_limit = model.max_seq_length

        t0 = time.perf_counter()
        vectors = model.encode(texts, batch_size=batch_size, normalize_embeddings=True,
                               convert_to_numpy=True, show_progress_bar=True).astype(np.float32)
    except (ConfigError, KeyError) as e:
        print(f"Hata: {e}", file=sys.stderr)
        return 1
    dim = vectors.shape[1]
    print(f"{len(vectors)} chunk embed edildi ({time.perf_counter() - t0:.1f} sn), boyut {dim}")

    # ---- doğrulama
    errors = []
    over = [(c["id"], n) for c, n in zip(chunks, token_counts) if n > token_limit]
    if over:
        errors.append(f"{len(over)} chunk token sınırını aşıyor (kesilirdi): {over[:5]}")
    if vectors.shape != (len(chunks), dim):
        errors.append(f"Vektör matrisi {vectors.shape}, beklenen ({len(chunks)}, {dim}).")
    if not np.isfinite(vectors).all():
        errors.append("Vektörlerde NaN/sonsuz değer var.")
    norms = np.linalg.norm(vectors, axis=1)
    if np.abs(norms - 1).max() > NORM_TOLERANCE:
        errors.append(f"Normalize olmayan vektör var (norm aralığı {norms.min():.4f}–{norms.max():.4f}).")

    match = 0.0
    tmp_file = CHUNKS_INDEX.with_suffix(".faiss.tmp")
    if not errors:
        index = faiss.IndexFlatIP(dim)
        index.add(vectors)
        CHUNKS_INDEX.parent.mkdir(exist_ok=True)
        faiss.write_index(index, str(tmp_file))
        loaded = faiss.read_index(str(tmp_file))
        if loaded.ntotal != len(chunks):
            errors.append(f"Diskten okunan indekste {loaded.ntotal} vektör var, beklenen {len(chunks)}.")
        else:
            k = min(top_k, len(chunks))
            match = search_matches_exact(loaded, vectors, k)
            if match < 1.0:
                errors.append(f"FAISS ilk {k} sonucu kesin aramayla uyuşmuyor ({match:.3f}).")

    if errors:
        tmp_file.unlink(missing_ok=True)
        print(f"\nDoğrulama BAŞARISIZ ({len(errors)} hata), dosyalar yazılmadı:", file=sys.stderr)
        for err in errors:
            print(f"  - {err}", file=sys.stderr)
        return 2

    tmp_file.replace(CHUNKS_INDEX)
    meta = {
        "schemaVersion": SCHEMA_VERSION,
        "createdAt": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "embedding": {"model": model_name, "dimensions": dim, "normalized": True,
                      "passagePrefix": passage_prefix, "queryPrefix": cfg.get("embedding.queryPrefix")},
        "vectorStore": {"library": "faiss", "index": "IndexFlatIP", "metric": "cosine (inner product)",
                        "file": CHUNKS_INDEX.name, "count": len(chunks)},
        "chunking": data["chunking"],
        "chunks": chunks,  # sıra önemli: FAISS vektörü i → chunks[i]
    }
    CHUNKS_META.write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")

    print("\nDoğrulama: tamam")
    print(f"  Vektör sayısı = chunk sayısı: {len(vectors)}, boyut {dim}, normalize")
    print(f"  Önek + özel tokenlar dahil: en fazla {max(token_counts)} / {token_limit} token")
    print(f"  Diskten okunan indeks, kesin aramayla uyumlu: {match:.3f}")
    for f in (CHUNKS_INDEX, CHUNKS_META):
        print(f"→ {rel(f)} ({f.stat().st_size / 1e6:.2f} MB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
