"""Arama doğru maddeyi buluyor mu? (LLM yok)

Kullanım:
    python tests/retrieval_test.py
    python tests/retrieval_test.py --show-misses

eval/retrieval.jsonl: her satır {"question": …, "articles": [doğru madde no'ları]}
("yayim" = yayım/değişiklik bilgisi chunk'ı). Sorunun doğru sayılması için ilk K sonuçta
listedeki maddelerden birine ait bir chunk olması yeterli.

Ölçüler:
    Hit@K  doğru maddenin ilk K sonuçta olduğu soruların oranı
    MRR    1 / (doğru maddenin ilk göründüğü sıra) ortalaması
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from config import ConfigError  # noqa: E402
from search import ChunkRetriever  # noqa: E402

EVAL_FILE = ROOT / "eval" / "retrieval.jsonl"
KS = (1, 3, 5)


def chunk_key(chunk: dict):
    md = chunk["metadata"]
    return md.get("article") or md.get("type")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--show-misses", action="store_true", help="ilk 3'e giremeyen soruları göster")
    args = ap.parse_args()

    items = [json.loads(l) for l in EVAL_FILE.read_text(encoding="utf-8").splitlines() if l.strip()]
    try:
        r = ChunkRetriever()
    except ConfigError as e:
        print(f"Hata: {e}", file=sys.stderr)
        return 1
    keys = [chunk_key(c) for c in r.chunks]
    _, order = r.rank_all([it["question"] for it in items])

    first_ranks = []
    for it, row in zip(items, order):
        gold = set(it["articles"])
        rank = next((pos + 1 for pos, i in enumerate(row) if keys[i] in gold), None)
        first_ranks.append(rank)
        if args.show_misses and (rank is None or rank > 3):
            top = [keys[i] for i in row[:3]]
            print(f"  ✗ sıra {rank}: {it['question']}  (beklenen {sorted(gold, key=str)}, ilk 3: {top})")

    n = len(items)
    print(f"{n} soru | model: {r.model_name} | {len(r.chunks)} chunk")
    for k in KS:
        print(f"  Hit@{k}: {sum(1 for x in first_ranks if x and x <= k) / n:.3f}")
    print(f"  MRR:   {sum(1 / x for x in first_ranks if x) / n:.3f}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
