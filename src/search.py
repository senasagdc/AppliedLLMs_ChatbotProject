"""Semantik arama (LLM yok): soru → e5 query embedding → FAISS → en yakın K chunk.

Chatbot bu dosyadaki ChunkRetriever'ı kullanacak ("ilk n satır" adımı).

Kullanım:
    python src/search.py "Dersten en geç ne zaman çekilebilirim?"
    python src/search.py "soru" --top 10

Puan = cosine benzerliği (vektörler normalize, IndexFlatIP iç çarpımı), 1'e yakın = çok benzer.

Hibrit arama (config.json › retrieval.hybrid): e5 sıralaması ile BM25 (kelime eşleşmesi) sıralaması
Reciprocal Rank Fusion ile birleştirilir: puan = 1/(k + e5 sırası) + w · 1/(k + BM25 sırası).
e5 "ara sınava raporluyken giremedim" gibi sorularda anlamca yakın ama yanlış maddeyi (devamsızlık)
öne alabiliyor; BM25 "ara sınav", "mazeret" gibi terimleri birebir eşleştirir. Türkçe ekler yüzünden
kelimeler ilk `stem` harfe kırpılır ("sınava", "sınavına" → "sınav"). Sıralama hibrit olsa da
sonuçtaki "score" e5 cosine'ı olarak kalır.
"""

from __future__ import annotations

import argparse
import json
import sys

import faiss
import numpy as np
from rank_bm25 import BM25Okapi
from sentence_transformers import SentenceTransformer

from config import CHUNKS_INDEX, CHUNKS_META, ConfigError, load_config, rel
from qa_index import normalize

STOPWORDS = frozenset(
    "ve ile bir bu şu o ne mi mı mu mü da de ki için gibi olan olarak veya ya ise daha en çok az kadar "
    "sonra önce nasıl neden kim kime hangi var yok midir ben benim biz siz olur olursa".split())


def bm25_tokens(text: str, stem: int) -> list[str]:
    """normalize → durak kelimeler atılır → her kelime ilk `stem` harfe kırpılır (0 = kırpma yok)."""
    words = [w for w in normalize(text).split() if w not in STOPWORDS]
    return [w[:stem] for w in words] if stem else words


class ChunkRetriever:
    def __init__(self, cfg=None, model: SentenceTransformer | None = None):
        cfg = cfg or load_config()
        if not CHUNKS_META.exists() or not CHUNKS_INDEX.exists():
            raise ConfigError(f"İndeks yok ({rel(CHUNKS_INDEX)}). Önce: python src/chunk.py && python src/embed.py")
        meta = json.loads(CHUNKS_META.read_text(encoding="utf-8"))

        # soru ve chunk'lar aynı modelle embed edilmeli, yoksa puanlar anlamsız olur
        model_name = cfg.get("embedding.model")
        if meta["embedding"]["model"] != model_name:
            raise ConfigError(f"İndeks '{meta['embedding']['model']}' ile kurulmuş, config.json '{model_name}' diyor. "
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
        self.model = model or SentenceTransformer(model_name)

        hy = cfg.get("retrieval.hybrid", None) or {}
        self.hybrid = bool(hy.get("enabled", False))
        if self.hybrid:
            self.stem = int(hy.get("stem", 5))
            self.rrf_k = float(hy.get("rrfK", 60))
            self.bm25_weight = float(hy.get("bm25Weight", 0.5))
            self.bm25 = BM25Okapi([bm25_tokens(c["text"], self.stem) for c in self.chunks])

    def embed_queries(self, questions: list[str]) -> np.ndarray:
        return self.model.encode([self.query_prefix + q for q in questions], normalize_embeddings=True,
                                 convert_to_numpy=True).astype(np.float32)

    def search(self, question: str, k: int | None = None) -> list[dict]:
        """→ [{"rank", "score", "id", "text", "metadata"}, …] sıraya göre ("score" = e5 cosine)."""
        k = min(k or self.top_k, len(self.chunks))
        cos, _, order = self._rank([question])
        idx = order[0][:k]
        return [{"rank": r + 1, "score": float(cos[0][i]), **self.chunks[i]} for r, i in enumerate(idx)]

    def rank_all(self, questions: list[str]) -> tuple[np.ndarray, np.ndarray]:
        """Test için: her soruda TÜM chunk'ları sıralar (doğru madde ilk K dışında kalsa da sırası görülsün).
        → (puanlar, sıra); puanlar sıraya hizalı (hibritte RRF puanı, değilse cosine)."""
        _, score, order = self._rank(questions)
        return np.take_along_axis(score, order, axis=1), order

    def _rank(self, questions: list[str]) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """→ (cosine, sıralama puanı, sıra). İlk ikisi [soru, chunk no]; sıra [soru, :] en iyiden kötüye.
        Hibrit kapalıysa sıralama puanı = cosine."""
        n = len(self.chunks)
        scores, idx = self.index.search(self.embed_queries(questions), n)
        cos = np.empty_like(scores)
        np.put_along_axis(cos, idx, scores, axis=1)
        if not self.hybrid:
            return cos, cos, idx
        inv = 1.0 / (self.rrf_k + np.arange(1, n + 1))
        fused = np.zeros((len(questions), n))
        for q, (question, dense) in enumerate(zip(questions, idx)):
            lexical = np.argsort(-self.bm25.get_scores(bm25_tokens(question, self.stem)), kind="stable")
            fused[q, dense] += inv
            fused[q, lexical] += self.bm25_weight * inv
        return cos, fused, np.argsort(-fused, axis=1, kind="stable")


def cite(hit: dict) -> str:
    """Kaynak gösterimi: "Bahçeşehir Üniversitesi Ana Yönetmeliği, Madde 6"."""
    md = hit["metadata"]
    where = f"Madde {md['article']}" if md.get("article") else md.get("title", "")
    return f"{md.get('document', md.get('source', ''))}, {where}"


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
        print(f"#{hit['rank']}  {hit['score']:.4f}  {hit['id']}  ({cite(hit)}, sayfa {hit['metadata'].get('pages')})")
        body = hit["text"].split("\n", 1)[-1]
        print("    " + (body[:220] + "…" if len(body) > 220 else body).replace("\n", "\n    ") + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
