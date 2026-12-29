"""ChromaDB wrapper.

One persistent collection holds all chunks. Each chunk stores metadata
(document_id, filename, category, page, label, chunk_index) so retrieval can
filter by category/document and return citation info. We pass our own
embeddings (Chroma's default embedder is disabled) to keep control of the
model used for both indexing and querying.
"""
from __future__ import annotations

from functools import lru_cache

from app.config import get_settings
from app.core.chunking import Chunk
from app.core.embeddings import get_embeddings

settings = get_settings()

COLLECTION = "documents"


@lru_cache
def _client():
    import chromadb
    from app.core.chroma_settings import chroma_settings

    # Телеметрия выключена явно (см. chroma_settings): ERROR-шум на каждую
    # операцию и случайные отправки исключены независимо от версии posthog.
    return chromadb.PersistentClient(
        path=str(settings.chroma_dir),
        settings=chroma_settings(),
    )


@lru_cache
def _collection():
    # embedding_function=None -> we always supply embeddings explicitly.
    return _client().get_or_create_collection(
        name=COLLECTION, metadata={"hnsw:space": "cosine"}
    )


def add_document_chunks(
    *, document_id: str, filename: str, category: str, chunks: list[Chunk],
    workspace_id: str,
) -> None:
    """Индексация чанков. workspace_id обязателен и пишется в metadata
    каждого чанка — основа retrieval-изоляции (Step 4)."""
    if not workspace_id:
        raise ValueError("add_document_chunks: workspace_id обязателен")
    if not chunks:
        return
    emb = get_embeddings()
    texts = [c.text for c in chunks]
    vectors = emb.embed(texts)
    ids = [f"{document_id}:{c.index}" for c in chunks]
    metadatas = [
        {
            "document_id": document_id,
            "filename": filename,
            "category": category,
            "page": c.page,
            "label": c.label or "",
            "chunk_index": c.index,
            "workspace_id": workspace_id,
        }
        for c in chunks
    ]
    _collection().add(ids=ids, documents=texts, embeddings=vectors, metadatas=metadatas)
    # Кэш BM25 по одному размеру коллекции протухает при замене чанка (Stage 11.5).
    from app.core import bm25 as bm25_module

    bm25_module.invalidate_bm25()


def delete_document(document_id: str, workspace_id: str) -> None:
    """Удаление чанков документа. workspace_id обязателен: без него удаление
    невозможно (защита от cross-workspace удаления)."""
    if not workspace_id:
        raise ValueError("delete_document: workspace_id обязателен")
    _collection().delete(where={
        "$and": [
            {"document_id": document_id},
            {"workspace_id": workspace_id},
        ]
    })
    from app.core import bm25 as bm25_module

    bm25_module.invalidate_bm25()


def query(
    *,
    text: str,
    workspace_id: str,
    top_k: int,
    category: str | None = None,
    document_ids: list[str] | None = None,
) -> list[dict]:
    """Retrieval entry point (chat RAG, agent tool, /api/search).

    Pipeline: vector ANN → optional BM25 fusion (RRF) → optional cross-encoder
    rerank → top_k. Advanced stages are opt-in via env (SEARCH_HYBRID /
    SEARCH_RERANK) so the plain demo stays lightweight.

    workspace_id ОБЯЗАТЕЛЕН (без default): query без него поднимает ValueError
    — защита от global fallback при неполной миграции. Чанки без workspace_id
    в metadata не возвращаются фильтром (Chroma where не матчит отсутствующее
    поле); их существование после migrate_chroma = баг миграции.
    """
    if not workspace_id:
        raise ValueError("vectorstore.query: workspace_id обязателен")
    where = _build_where(workspace_id, category, document_ids)
    emb = get_embeddings()

    count = _collection().count()
    if count == 0:
        return []

    use_hybrid = settings.search_hybrid
    use_rerank = settings.search_rerank
    n_candidates = max(top_k, settings.retrieval_candidates) if (use_hybrid or use_rerank) else top_k
    # Chroma падает (RuntimeError "ef or M is too small"), если запросить
    # больше элементов, чем есть в индексе, — ограничиваем пул размером базы.
    n_candidates = min(n_candidates, count)

    qvec = emb.embed_query(text)
    try:
        res = _collection().query(
            query_embeddings=[qvec],
            n_results=n_candidates,
            where=where or None,
            include=["documents", "metadatas", "distances"],
        )
    except RuntimeError:
        # chromadb 0.5.x: после удалений HNSW-индекс может перейти в состояние,
        # где любой запрос падает («ef or M is too small»). Не роняем чат —
        # считаем ближайшие соседей сами по эмбеддингам коллекции (brute-force).
        res = _brute_force_query(qvec, n_candidates, where)

    ids = res.get("ids", [[]])[0]
    docs = res.get("documents", [[]])[0]
    metas = res.get("metadatas", [[]])[0]
    dists = res.get("distances", [[]])[0]

    hits: list[dict] = []
    for chunk_id, doc, meta, dist in zip(ids, docs, metas, dists):
        hits.append(
            {
                "id": chunk_id,
                "text": doc,
                "document_id": meta.get("document_id"),
                "filename": meta.get("filename"),
                "category": meta.get("category"),
                "page": meta.get("page"),
                "label": meta.get("label") or None,
                "chunk_index": meta.get("chunk_index"),
                # cosine distance -> similarity
                "score": round(1.0 - float(dist), 4),
            }
        )

    if use_hybrid:
        hits = _fuse_with_bm25(
            text=text, vector_hits=hits, n_candidates=n_candidates,
            category=category, document_ids=document_ids,
            workspace_id=workspace_id,
        )

    if use_rerank:
        from app.core.rerank import rerank

        hits = rerank(text, hits)[:top_k]
        import math

        for h in hits:
            # cross-encoder logits -> bounded 0..1 for the UI percent display
            h["score"] = round(1.0 / (1.0 + math.exp(-h["score"] * 4)), 4)
    else:
        hits = hits[:top_k]
    return hits


def _brute_force_query(
    qvec: list[float], n_results: int, where: dict | None
) -> dict:
    """Запасной поиск numpy-косинусом по всем эмбеддингам коллекции.

    Включается, когда HNSW-индекс повреждён (RuntimeError). Для демо-объёмов
    (сотни фрагментов) работает за миллисекунды.
    """
    import numpy as np

    data = _collection().get(
        where=where or None,
        include=["embeddings", "documents", "metadatas"],
    )
    embeddings = data.get("embeddings") or []
    docs = data.get("documents") or []
    metas = data.get("metadatas") or []
    ids = data.get("ids") or []
    if not embeddings:
        return {"ids": [[]], "documents": [[]], "metadatas": [[]], "distances": [[]]}

    q = np.array(qvec, dtype=np.float32)
    matrix = np.array(embeddings, dtype=np.float32)
    norms = np.linalg.norm(matrix, axis=1) * np.linalg.norm(q)
    norms[norms == 0] = 1e-9
    similarities = (matrix @ q) / norms
    order = np.argsort(-similarities)[:n_results]

    return {
        "ids": [[ids[i] for i in order]],
        "documents": [[docs[i] for i in order]],
        "metadatas": [[metas[i] for i in order]],
        "distances": [[float(1.0 - similarities[i]) for i in order]],
    }


def _fuse_with_bm25(
    *,
    text: str,
    vector_hits: list[dict],
    n_candidates: int,
    category: str | None,
    document_ids: list[str] | None,
    workspace_id: str,
) -> list[dict]:
    from app.core.bm25 import bm25_search, rrf_fuse

    vec_ranking = {h["id"]: h["score"] for h in vector_hits}
    lex_ranking = bm25_search(
        text=text, top_k=n_candidates, category=category, document_ids=document_ids
    )
    fused = rrf_fuse([vec_ranking, lex_ranking])

    by_id = {h["id"]: h for h in vector_hits}
    # BM25-only хиты вне векторного пула подтягиваются одним Chroma-get с
    # обязательным where по workspace (изоляция: раньше гибрид держался на том,
    # что такие хиты просто отбрасывались — F16, Stage 11.4).
    missing = [chunk_id for chunk_id in fused if chunk_id not in by_id]
    if missing:
        res = _collection().get(
            ids=missing,
            where={"workspace_id": workspace_id},
            include=["documents", "metadatas"],
        )
        for chunk_id, doc, meta in zip(res.get("ids") or [], res.get("documents") or [],
                                       res.get("metadatas") or []):
            by_id[chunk_id] = {
                "id": chunk_id,
                "text": doc,
                "document_id": meta.get("document_id"),
                "filename": meta.get("filename"),
                "category": meta.get("category"),
                "page": meta.get("page"),
                "label": meta.get("label") or None,
                "chunk_index": meta.get("chunk_index"),
                # Векторной оценки у lex-хита нет; score=None вместо выдумки.
                "score": None,
            }

    ordered = [by_id[i] for i in sorted(fused, key=fused.get, reverse=True) if i in by_id]
    return ordered[:n_candidates]


def _build_where(workspace_id: str, category: str | None,
                 document_ids: list[str] | None) -> dict:
    """Chroma where: workspace_id всегда первым условием изоляции."""
    clauses: list[dict] = [{"workspace_id": workspace_id}]
    if category and category != "All":
        clauses.append({"category": category})
    if document_ids:
        clauses.append({"document_id": {"$in": document_ids}})
    if len(clauses) == 1:
        return clauses[0]
    return {"$and": clauses}
