"""Soru-cevap eşiği seçimi: hangi skordan sonra LLM'siz hazır cevap vermek güvenli? (LLM yok)

Kullanım:
    python tests/threshold_test.py
    python tests/threshold_test.py --show-errors

İki örnek kaynağı:
  1) eval/answers.jsonl: veri setinde OLMAYAN ifadeler.
       expect=qa        → qa_id grubuna eşleşmeli (hazır cevap)
       expect=rag       → yönetmelikte var, veri setinde yok → LLM'e gitmeli
       expect=not_found → yönetmelikle ilgili ama yönetmelikte yok → LLM'e gidip "bulamadım" demeli
       expect=off_topic → alakasız → konu dışı mesajı
       expect=greeting / injection → hazır cevaba eşleşmemeli (selamlama ayrıca kuralla yakalanacak)
  2) Biri-hariç (leave-one-out): veri setindeki her soru, kendisi çıkarılarak aranır. En yakın soru
     aynı gruptansa doğru, başka gruptansa yanlış eşleşme örneğidir.

Hazır cevap kuralı:  skor ≥ yüksek eşik  VE  başka cevap grubuna fark ≥ fark eşiği
Hedef: yanlış hazır cevap 0 (yanlış cevap vermek, LLM'e gitmekten çok daha kötü), bunun içinde kapsama en yüksek.

Konu dışı kuralı:  max(soru-cevap skoru, en iyi chunk skoru) < düşük eşik
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from config import ConfigError  # noqa: E402
from qa_index import QARetriever  # noqa: E402
from search import ChunkRetriever  # noqa: E402

EVAL_FILE = ROOT / "eval" / "answers.jsonl"
HIGH_GRID = [round(x, 3) for x in np.arange(0.90, 0.991, 0.005)]
MARGIN_GRID = [0.0, 0.005, 0.01, 0.02, 0.03]


def describe(values: list[float]) -> str:
    if not values:
        return "-"
    return f"min {min(values):.3f} · medyan {statistics.median(values):.3f} · max {max(values):.3f}"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--show-errors", action="store_true", help="seçilen eşikte yanlış/kaçan eşleşmeleri göster")
    args = ap.parse_args()
    items = [json.loads(l) for l in EVAL_FILE.read_text(encoding="utf-8").splitlines() if l.strip()]
    try:
        qa = QARetriever()
        chunks = ChunkRetriever(model=qa.model)  # aynı model, bir kez yüklenir
    except ConfigError as e:
        print(f"Hata: {e}", file=sys.stderr)
        return 1

    # ---- örnekler: (kaynak, soru, beklenen, eşleşme)
    qs = [it["question"] for it in items]
    scores, order = qa.rank_all(qs)
    chunk_top, _ = chunks.index.search(chunks.embed_queries(qs), 1)
    rows = []
    for it, s, o, c in zip(items, scores, order, chunk_top[:, 0]):
        m = qa.best(s, o)
        rows.append({"src": "eval", "q": it["question"], "expect": it["expect"], "gold": it.get("qa_id"),
                     "m": m, "chunk": float(c)})
    loo_scores, loo_order = qa.rank_all([x["soru"] for x in qa.items])
    for i, (x, s, o) in enumerate(zip(qa.items, loo_scores, loo_order)):
        rows.append({"src": "loo", "q": x["soru"], "expect": "qa", "gold": x["id"], "m": qa.best(s, o, skip=i)})
    # tek ifadeli gruplarda biri-hariç örneğin doğru cevabı yok: bunlar "eşleşmemeli" örneği sayılır
    group_size = {}
    for x in qa.items:
        group_size[x["id"]] = group_size.get(x["id"], 0) + 1
    for r in rows:
        if r["src"] == "loo" and group_size[r["gold"]] == 1:
            r["expect"] = "rag"

    # ---- skor dağılımları
    print(f"{len(qa.items)} veri seti sorusu, {len(items)} test sorusu | model: {qa.model.model_card_data.base_model or ''}")
    print("\nSoru-cevap skoru (en yakın veri seti sorusu), kategoriye göre:")
    cats = [("eval qa, doğru grup", lambda r: r["src"] == "eval" and r["expect"] == "qa" and r["m"]["id"] == r["gold"]),
            ("eval qa, YANLIŞ grup", lambda r: r["src"] == "eval" and r["expect"] == "qa" and r["m"]["id"] != r["gold"]),
            ("biri-hariç, doğru grup", lambda r: r["src"] == "loo" and r["m"]["id"] == r["gold"]),
            ("biri-hariç, YANLIŞ grup", lambda r: r["src"] == "loo" and r["m"]["id"] != r["gold"])]
    cats += [(f"eval {e}", (lambda e: lambda r: r["src"] == "eval" and r["expect"] == e)(e))
             for e in ("rag", "not_found", "off_topic", "greeting", "injection")]
    for name, f in cats:
        sel = [r for r in rows if f(r)]
        print(f"  {name:<26} n={len(sel):<4} skor: {describe([r['m']['score'] for r in sel])}"
              f"   fark: {describe([r['m']['margin'] for r in sel])}")

    # ---- yüksek eşik taraması
    def outcome(r, t, mg):
        """'correct' doğru hazır cevap, 'wrong' yanlış hazır cevap, 'llm' LLM'e gider."""
        if r["m"]["score"] < t or r["m"]["margin"] < mg:
            return "llm"
        return "correct" if r["expect"] == "qa" and r["m"]["id"] == r["gold"] else "wrong"

    positives = [r for r in rows if r["expect"] == "qa"]
    print(f"\nYüksek eşik taraması ({len(rows)} örnek; {len(positives)} tanesinin hazır cevabı var):")
    print("  eşik   fark   doğru hazır cevap   yanlış hazır cevap")
    best = None
    for mg in MARGIN_GRID:
        for t in HIGH_GRID:
            res = [outcome(r, t, mg) for r in rows]
            correct, wrong = res.count("correct"), res.count("wrong")
            if wrong == 0 and (best is None or correct > best[2]):
                best = (t, mg, correct)
            if t in (0.90, 0.92, 0.94, 0.95, 0.96, 0.97, 0.98):
                print(f"  {t:.3f}  {mg:.3f}  {correct:>4} ({correct / len(positives):.0%})"
                      f"         {wrong:>4}")
    if best:
        t, mg, correct = best
        print(f"\n→ Yanlış hazır cevap 0 olan en geniş ayar: skor ≥ {t:.3f} ve fark ≥ {mg:.3f}: "
              f"{correct}/{len(positives)} ({correct / len(positives):.0%}) soru LLM'siz cevaplanır.")
        ev = [r for r in rows if r["src"] == "eval"]
        direct = sum(outcome(r, t, mg) != "llm" for r in ev)
        print(f"  Test setinde: {direct}/{len(ev)} soru hazır cevap, gerisi LLM'e / diğer yollara.")
        if args.show_errors:
            print("\n  Kaçanlar (test setinde hazır cevabı olduğu halde LLM'e gidenler):")
            for r in ev:
                if r["expect"] == "qa" and outcome(r, t, mg) == "llm":
                    ok = "doğru grup" if r["m"]["id"] == r["gold"] else f"yanlış grup {r['m']['id']}"
                    print(f"    {r['m']['score']:.3f}/{r['m']['margin']:.3f}  {r['q']}  →  {r['m']['soru']} ({ok})")

    # ---- düşük eşik: konu dışı
    print("\nKonu dışı ayrımı: max(soru-cevap skoru, en iyi chunk skoru):")
    ev = [r for r in rows if r["src"] == "eval"]
    for e in ("qa", "rag", "not_found", "off_topic", "greeting", "injection"):
        vals = [max(r["m"]["score"], r["chunk"]) for r in ev if r["expect"] == e]
        print(f"  {e:<10} n={len(vals):<3} {describe(vals)}")
    if args.show_errors:
        print("\n  Test sorularının tamamı (soru-cevap skoru / chunk skoru):")
        for r in sorted(ev, key=lambda r: max(r["m"]["score"], r["chunk"])):
            if r["expect"] != "qa":
                print(f"    {r['m']['score']:.3f} / {r['chunk']:.3f}  [{r['expect']}] {r['q']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
