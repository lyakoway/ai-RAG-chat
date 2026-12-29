"""Lexical BM25 search over the Chroma collection.

Hybrid retrieval = BM25 (exact terms, numbers, product names) + vector search
(semantic similarity), fused with Reciprocal Rank Fusion. The BM25 index is a
snapshot of the whole collection, cached by (collection size, generation):
add/delete bumps the generation via invalidate_bm25(), so replacing a chunk
with the same collection size cannot leave a stale index. Candidate filtering
reads metadata from the snapshot — no per-candidate Chroma lookups.
"""
from __future__ import annotations

import re
from functools import lru_cache
from typing import NamedTuple

from app.config import get_settings

settings = get_settings()

_WORD_RE = re.compile(r"\w+", re.UNICODE)


def tokenize(text: str) -> list[str]:
    return [t.lower() for t in _WORD_RE.findall(text)]


class _Snapshot(NamedTuple):
    ids: list[str]
    docs: list[str]
    metas: list[dict]


_generation = 0


def invalidate_bm25() -> None:
    """Сброс кэша BM25: вызывается из vectorstore после добавления/удаления чанков."""
    global _generation
    _generation += 1
    _index_for_corpus.cache_clear()


def _collection_snapshot() -> _Snapshot:
    from app.core.vectorstore import _collection

    data = _collection().get(include=["documents", "metadatas"])
    return _Snapshot(
        ids=data.get("ids") or [],
        docs=data.get("documents") or [],
        metas=data.get("metadatas") or [],
    )


@lru_cache
def _index_for_corpus(count: int, generation: int):
    """BM25-индекс кэшируется парой (размер коллекции, поколение).

    Только count недостаточно: замена чанка (delete+add) размер не меняет.
    """
    from rank_bm25 import BM25Okapi

    snapshot = _collection_snapshot()
    if not snapshot.docs:
        return snapshot, None
    corpus = [tokenize(d) for d in snapshot.docs]
    return snapshot, BM25Okapi(corpus)


def bm25_search(
    *, text: str, top_k: int, category: str | None = None, document_ids: list[str] | None = None
) -> dict[str, float]:
    """Returns {chunk_id: bm25_score} for the top-k lexical matches.

    Один get на поколение индекса; фильтр — по метаданным снапшота.
    """
    from app.core.vectorstore import _collection

    snapshot, bm25 = _index_for_corpus(_collection().count(), _generation)
    if bm25 is None or not text.strip():
        return {}

    scores = bm25.get_scores(tokenize(text))
    order = sorted(range(len(snapshot.docs)), key=lambda i: scores[i], reverse=True)

    out: dict[str, float] = {}
    for i in order:
        if scores[i] <= 0:
            continue
        meta = snapshot.metas[i]
        if category and category != "All" and meta.get("category") != category:
            continue
        if document_ids and meta.get("document_id") not in document_ids:
            continue
        out[snapshot.ids[i]] = float(scores[i])
        if len(out) >= top_k:
            break
    return out


def rrf_fuse(rankings: list[dict[str, float]], k: int = 60) -> dict[str, float]:
    """Reciprocal Rank Fusion: score = Σ 1/(k + rank_i). Input: {id: score}."""
    fused: dict[str, float] = {}
    for ranking in rankings:
        for rank, chunk_id in enumerate(
            sorted(ranking, key=lambda i: ranking[i], reverse=True), start=1
        ):
            fused[chunk_id] = fused.get(chunk_id, 0.0) + 1.0 / (k + rank)
    return fused
