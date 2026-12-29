"""Stage 11: гибридный retrieval в масштабе — fusion BM25-хитов и кэш BM25.

11.4 (F16): _fuse_with_bm25 отбрасывал BM25-only хиты вне векторного пула.
Подтягивание обязано идти одним Chroma-get с обязательным where по workspace —
изоляция гибрида раньше держалась на самом отбрасывании.
11.5 (F17): кэш BM25 по размеру коллекции протухал при замене чанка (count
не меняется), а фильтр кандидатов делал get на каждого кандидата (N+1).
"""
from __future__ import annotations

import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE))

from app.core.chunking import Chunk


def _vector_hits() -> list[dict]:
    return [
        {"id": "d1:0", "text": "Чанк векторного пула", "document_id": "d1",
         "filename": "a.docx", "category": "General", "page": 1, "label": None,
         "chunk_index": 0, "score": 0.9},
    ]


def _lex_meta(workspace_id: str = "default") -> dict:
    return {"document_id": "d2", "filename": "b.docx", "category": "General",
            "page": 1, "label": "", "chunk_index": 0, "workspace_id": workspace_id}


class FakeCollection:
    """Коллекция, отдающая один lex-чанк; where по workspace эмулируется."""

    def __init__(self, workspace_id: str = "default") -> None:
        self.workspace_id = workspace_id
        self.get_kwargs: dict | None = None

    def get(self, **kw):
        self.get_kwargs = kw
        # Chroma-семантика: where возвращает только чанки с этим значением поля.
        wanted = (kw.get("where") or {}).get("workspace_id")
        if wanted != self.workspace_id:
            return {"ids": [], "documents": [], "metadatas": []}
        return {"ids": ["d2:0"], "documents": ["Ставка Омега 555."],
                "metadatas": [_lex_meta(self.workspace_id)]}


class TestFusionPullsBm25OnlyHits:
    def test_bm25_only_hit_is_included(self, monkeypatch):
        from app.core import bm25, vectorstore

        monkeypatch.setattr(bm25, "bm25_search", lambda **kw: {"d2:0": 3.2})
        fake = FakeCollection()
        monkeypatch.setattr(vectorstore, "_collection", lambda: fake)

        out = vectorstore._fuse_with_bm25(
            text="ставка омега", vector_hits=_vector_hits(), n_candidates=5,
            category=None, document_ids=None, workspace_id="default",
        )
        assert "d2:0" in {h["id"] for h in out}

    def test_pull_is_one_get_with_workspace_where(self, monkeypatch):
        from app.core import bm25, vectorstore

        monkeypatch.setattr(bm25, "bm25_search", lambda **kw: {"d2:0": 3.2})
        fake = FakeCollection()
        monkeypatch.setattr(vectorstore, "_collection", lambda: fake)

        vectorstore._fuse_with_bm25(
            text="ставка омега", vector_hits=_vector_hits(), n_candidates=5,
            category=None, document_ids=None, workspace_id="default",
        )
        assert fake.get_kwargs is not None
        assert (fake.get_kwargs.get("where") or {}).get("workspace_id") == "default"

    def test_pulled_hit_ranked_by_fusion(self, monkeypatch):
        """Порядок — по fused-рангу: d1 (топ dense) выше подтянутого d2, d2 выше
        слабого векторного d3."""
        from app.core import bm25, vectorstore

        monkeypatch.setattr(bm25, "bm25_search", lambda **kw: {"d2:0": 5.0})
        fake = FakeCollection()
        monkeypatch.setattr(vectorstore, "_collection", lambda: fake)

        hits = [
            {"id": "d1:0", "text": "сильный", "document_id": "d1", "filename": "a.docx",
             "category": "General", "page": 1, "label": None, "chunk_index": 0, "score": 0.95},
            {"id": "d3:0", "text": "слабый", "document_id": "d3", "filename": "c.docx",
             "category": "General", "page": 1, "label": None, "chunk_index": 0, "score": 0.5},
        ]
        out = vectorstore._fuse_with_bm25(
            text="ставка омега", vector_hits=hits, n_candidates=5,
            category=None, document_ids=None, workspace_id="default",
        )
        assert [h["id"] for h in out] == ["d1:0", "d2:0", "d3:0"]
        assert out[1]["score"] is None  # у подтянутого хита нет векторной оценки

    def test_other_workspace_bm25_hit_is_excluded(self, monkeypatch):
        """Чанк другого workspace с точным совпадением запроса не попадает в выдачу."""
        from app.core import bm25, vectorstore

        monkeypatch.setattr(bm25, "bm25_search", lambda **kw: {"d2:0": 3.2})
        fake = FakeCollection(workspace_id="ws-other")
        monkeypatch.setattr(vectorstore, "_collection", lambda: fake)

        out = vectorstore._fuse_with_bm25(
            text="ставка омега", vector_hits=_vector_hits(), n_candidates=5,
            category=None, document_ids=None, workspace_id="default",
        )
        assert {h["id"] for h in out} == {"d1:0"}


class _InMemoryCollection:
    """Минимальная in-memory коллекция: add/delete/get/count.

    Требуется для проверки протухшего кэша BM25: замена чанка с тем же
    размером коллекции не должна оставлять старый индекс.
    """

    def __init__(self) -> None:
        self.docs: dict[str, tuple[str, dict]] = {}
        self.get_calls = 0

    def add(self, ids, documents, embeddings=None, metadatas=None):
        for i, d, m in zip(ids, documents, metadatas):
            self.docs[i] = (d, m)

    def delete(self, where=None, ids=None):
        if where and "$and" in where:
            clauses = where["$and"]
            doc_id = next(c["document_id"] for c in clauses if "document_id" in c)
            self.docs = {k: v for k, v in self.docs.items()
                         if v[1].get("document_id") != doc_id}

    def get(self, include=None, ids=None, where=None, **kw):
        self.get_calls += 1
        items = self.docs.items()
        if ids is not None:
            items = [(i, v) for i, v in items if i in ids]
        return {
            "ids": [i for i, _ in items],
            "documents": [v[0] for _, v in items],
            "metadatas": [v[1] for _, v in items],
        }

    def count(self):
        return len(self.docs)


def _setup(monkeypatch) -> _InMemoryCollection:
    from app.core import bm25, vectorstore

    fake = _InMemoryCollection()
    monkeypatch.setattr(vectorstore, "_collection", lambda: fake)
    bm25.invalidate_bm25()
    return fake


def _add_chunk(document_id: str, text: str) -> None:
    from app.core import vectorstore

    vectorstore.add_document_chunks(
        document_id=document_id, filename=f"{document_id}.docx", category="General",
        chunks=[Chunk(index=0, text=text, page=1, label=None)],
        workspace_id="default",
    )


class TestBm25CacheInvalidation:
    def test_index_rebuilds_after_delete_and_add(self, monkeypatch):
        """F17: замена чанка с тем же count не должна оставлять старый индекс.

        Корпус из шести чанков: на микро-корпусе из одного документа rank_bm25
        даёт отрицательный idf (известная особенность BM25Okapi) — это не то,
        что тестируется.
        """
        from app.core import bm25

        _setup(monkeypatch)
        for i in range(5):
            _add_chunk(f"dfill{i}", f"Обычный текст документа {i} про склады и отгрузки")
        _add_chunk("dA", "Уникальное слово Клаберберг в тестовом чанке")
        assert "dA:0" in bm25.bm25_search(text="клаберберг", top_k=5)

        from app.core import vectorstore

        vectorstore.delete_document("dA", "default")
        _add_chunk("dB", "Совершенно другое слово Флюгельхорн в новом чанке")

        assert "dB:0" in bm25.bm25_search(text="флюгельхорн", top_k=5)
        assert "dA:0" not in bm25.bm25_search(text="клаберберг", top_k=5)

    def test_bm25_search_uses_at_most_two_gets(self, monkeypatch):
        """N+1: фильтр кандидатов — по метаданным снапшота, не get на каждого."""
        from app.core import bm25

        fake = _setup(monkeypatch)
        for i in range(6):
            _add_chunk(f"d{i}", f"Общий текст документа номер {i} про склад и отгрузку")

        bm25.bm25_search(text="склад", top_k=3, category="General")
        assert fake.get_calls <= 2
