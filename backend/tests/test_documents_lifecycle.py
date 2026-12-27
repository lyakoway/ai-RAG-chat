"""Stage 7: lifecycle defects found by the 2026-12-06 audit.

Both guards were red on the code before the fix:
- DELETE of own document raised TypeError (delete_document called without
  workspace_id) — no test covered a successful delete, only the 404 cases;
- the demo pack checked for existing files without a workspace filter, so the
  second workspace got 0 documents.
"""
import io
import time

DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
WS_A, WS_B = "ws-life-a", "ws-life-b"
MARKER = "Альфа-зонд-7391"


def _docx(text: str) -> bytes:
    from docx import Document

    buf = io.BytesIO()
    d = Document()
    d.add_paragraph(text)
    d.save(buf)
    return buf.getvalue()


def _upload(client, ws, name, text):
    r = client.post("/api/documents", files={"file": (name, _docx(text), DOCX_MIME)},
                    data={"category": "General"}, headers={"X-Workspace": ws})
    assert r.status_code == 201, r.text
    return r.json()


def _wait_ready(client, ws, doc_id):
    for _ in range(80):
        doc = client.get(f"/api/documents/{doc_id}", headers={"X-Workspace": ws}).json()
        if doc["status"] != "processing":
            assert doc["status"] == "ready", doc
            return
        time.sleep(0.25)
    raise AssertionError("ingestion did not finish")


class TestDeleteOwn:
    def test_delete_own_document_removes_all_layers(self, client):
        from app.config import get_settings
        from app.core import vectorstore
        from app.db.models import Document
        from app.db.session import SessionLocal

        doc = _upload(client, WS_A, "lifecycle.docx", f"Уникальный маркер {MARKER} для проверки удаления.")
        _wait_ready(client, WS_A, doc["id"])
        file_path = get_settings().upload_dir / f"{doc['id']}.docx"
        assert file_path.exists()

        r = client.delete(f"/api/documents/{doc['id']}", headers={"X-Workspace": WS_A})
        assert r.status_code == 204, r.text
        assert client.get(f"/api/documents/{doc['id']}", headers={"X-Workspace": WS_A}).status_code == 404
        assert not file_path.exists()
        hits = vectorstore.query(text=MARKER, workspace_id=WS_A, top_k=5)
        assert all(h["document_id"] != doc["id"] for h in hits)
        db = SessionLocal()
        try:
            assert db.get(Document, doc["id"]) is None
        finally:
            db.close()


class TestDemoScoped:
    def test_demo_pack_loads_in_a_second_workspace(self, client):
        first = client.post("/api/documents/demo", headers={"X-Workspace": WS_A})
        second = client.post("/api/documents/demo", headers={"X-Workspace": WS_B})
        assert first.status_code == 201 and second.status_code == 201
        assert len(first.json()) > 0
        assert len(second.json()) == len(first.json())
        listed = client.get("/api/documents", headers={"X-Workspace": WS_B}).json()
        assert len(listed) == len(first.json())
