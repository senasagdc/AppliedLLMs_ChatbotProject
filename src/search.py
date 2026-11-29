"""Semantik arama (LLM yok): soru → e5 query embedding → FAISS → en yakın K chunk.

Chatbot bu dosyadaki ChunkRetriever'ı kullanacak ("ilk n satır" adımı).

Kullanım:
    python src/search.py "Dersten en geç ne zaman çekilebilirim?"
    python src/search.py "soru" --top 10

Puan = cosine benzerliği (vektörler normalize, IndexFlatIP iç çarpımı), 1'e yakın = çok benzer.
"""

from __future__ import annotations

import argparse
import json
import sys

import faiss
import numpy as np

from config import CHUNKS_INDEX, CHUNKS_META, ConfigError, load_config, rel
from embedder import Embedder, load_embedder


class ChunkRetriever:
    def __init__(self, cfg=None, model: Embedder | None = None):
        cfg = cfg or load_config()
        if not CHUNKS_META.exists() or not CHUNKS_INDEX.exists():
            raise ConfigError(f"İndeks yok ({rel(CHUNKS_INDEX)}). Önce: python src/chunk.py && python src/embed.py")
        meta = json.loads(CHUNKS_META.read_text(encoding="utf-8"))

        # soru ve chunk'lar aynı modelle embed edilmeli, yoksa puanlar anlamsız olur
        model_name = cfg.get("embedding.model")
        if meta["embedding"]["model"] != model_name:
            raise ConfigError(f"İndeks '{meta['embedding']['model']}' ile kurulmuş, config.json '{model_name}' diyor. "
                              "İndeksi yeniden oluştur: python src/embed.py")
        backend = cfg.get("embedding.backend", "sentence-transformers")
        if meta["embedding"].get("backend") != backend:
            raise ConfigError(f"İndeks '{meta['embedding'].get('backend')}' backend'iyle kurulmuş, config.json "
                              f"'{backend}' diyor (int8 ve fp32 vektörleri birebir aynı değil). "
                              "İndeksi yeniden oluştur: python src/embed.py")
        self.model_name = model_name
        self.chunks = meta["chunks"]
        self.index = faiss.read_index(str(CHUNKS_INDEX))
        if self.index.ntotal != len(self.chunks):
            raise ConfigError(f"{rel(CHUNKS_INDEX)}'te {self.index.ntotal} vektör, meta'da {len(self.chunks)} chunk var. "
                              "İndeksi yeniden oluştur: python src/embed.py")
        self.query_prefix = meta["embedding"]["queryPrefix"]
        self.top_k = int(cfg.get("retrieval.topK"))
        # model dışarıdan verilebilir: ileride soru-cevap indeksi de aynı modeli kullanacak (iki kez yüklenmesin)
        self.model = model or load_embedder(cfg)

    def embed_queries(self, questions: list[str]) -> np.ndarray:
        return self.model.encode([self.query_prefix + q for q in questions])

    def search(self, question: str, k: int | None = None) -> list[dict]:
        """→ [{"rank", "score", "id", "text", "metadata"}, …] puana göre azalan."""
        k = min(k or self.top_k, len(self.chunks))
        scores, idx = self.index.search(self.embed_queries([question]), k)
        return [{"rank": r + 1, "score": float(s), **self.chunks[i]}
                for r, (s, i) in enumerate(zip(scores[0], idx[0]))]

    def rank_all(self, questions: list[str]) -> tuple[np.ndarray, np.ndarray]:
        """Test için: her soruda TÜM chunk'ları sıralar (doğru madde ilk K dışında kalsa da sırası görülsün)."""
        return self.index.search(self.embed_queries(questions), self.index.ntotal)


def main() -> int:
    ap = argparse.ArgumentParser(description="Yönetmelik chunk'larında semantik arama.")
    ap.add_argument("question")
    ap.add_argument("--top", type=int, default=None, help="kaç sonuç (varsayılan config › retrieval.topK)")
    args = ap.parse_args()
    try:
        retriever = ChunkRetriever()
    except ConfigError as e:
        print(f"Hata: {e}", file=sys.stderr)
        return 1
    print(f"Soru: {args.question}\n")
    for hit in retriever.search(args.question, args.top):
        md = hit["metadata"]
        where = f"MADDE {md['article']}" if md.get("article") else md.get("title", "")
        print(f"#{hit['rank']}  {hit['score']:.4f}  {hit['id']}  ({where}, sayfa {md.get('pages')})")
        body = hit["text"].split("\n", 1)[-1]
        print("    " + (body[:220] + "…" if len(body) > 220 else body).replace("\n", "\n    ") + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
