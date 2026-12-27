"""Stage 9: guard'ы пределов ресурсов при обработке документов.

9.1 — распакованный объём docx/xlsx (zip-члены) проверяется до диспетчеризации:
архивная бомба не должна попадать в парсер. 9.2 — предел страниц и символов
после парсинга. 9.3 — текст ошибки для пользователя без внутренних путей;
полный traceback уходит в лог.
"""
import io
import logging
import zipfile

import pytest

from app.config import get_settings
from app.parsers.base import ParseError, parse_document

DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _docx_bytes(text: str) -> bytes:
    from docx import Document

    buf = io.BytesIO()
    document = Document()
    document.add_paragraph(text)
    document.save(buf)
    return buf.getvalue()


def _docx_with_member_of_spaces(member_bytes: int) -> bytes:
    """Валидный docx, у которого word/document.xml заменён членом из пробелов:
    на диске сжимается хорошо, распакованный размер — member_bytes."""
    source = zipfile.ZipFile(io.BytesIO(_docx_bytes("исходный текст")))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as rebuilt:
        for item in source.infolist():
            data = (b" " * member_bytes
                    if item.filename == "word/document.xml"
                    else source.read(item.filename))
            rebuilt.writestr(item, data)
    return out.getvalue()


def _pdf_file(tmp_path, pages: int):
    reportlab = pytest.importorskip("reportlab")
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas

    path = tmp_path / "guard.pdf"
    c = canvas.Canvas(str(path), pagesize=A4)
    c.setFont("Helvetica", 12)
    for i in range(pages):
        c.drawString(72, 720, f"Guard page {i + 1}")
        c.showPage()
    c.save()
    return path


def _new_document(db, filename: str, content_type: str):
    from app.db.models import Document

    doc = Document(
        filename=filename, content_type=content_type, category="Guard",
        status="processing", workspace_id="default",
    )
    db.add(doc)
    db.commit()
    db.refresh(doc)
    return doc


class TestUnpackedSize:
    def test_docx_over_unpacked_limit_rejected(self, tmp_path, monkeypatch):
        monkeypatch.setattr(get_settings(), "max_unpacked_mb", 1)
        path = tmp_path / "bomb.docx"
        path.write_bytes(_docx_with_member_of_spaces(5 * 1024 * 1024))
        with pytest.raises(ParseError, match="превышает лимит"):
            parse_document(path, DOCX_MIME)

    def test_normal_docx_within_limit_parses(self, tmp_path):
        path = tmp_path / "ok.docx"
        path.write_bytes(_docx_bytes("Обычный текст документа о политике."))
        segments = parse_document(path, DOCX_MIME)
        assert segments and "Обычный текст" in segments[0].text

    @pytest.mark.parametrize("name, mime", [
        ("broken.docx", DOCX_MIME),
        ("broken.xlsx", XLSX_MIME),
    ])
    def test_corrupted_zip_gives_clear_parse_error(self, tmp_path, name, mime):
        path = tmp_path / name
        path.write_bytes(b"not a document at all")
        with pytest.raises(ParseError, match="повреждён"):
            parse_document(path, mime)


class TestPagesAndCharsLimit:
    def test_pdf_over_page_limit_ends_in_error(self, tmp_path, monkeypatch):
        monkeypatch.setattr(get_settings(), "max_doc_pages", 3)
        from app.core.ingestion import ingest_document
        from app.db.session import SessionLocal

        db = SessionLocal()
        doc = _new_document(db, "guard.pdf", "application/pdf")
        try:
            ingest_document(db, doc, _pdf_file(tmp_path, pages=5))
            assert doc.status == "error"
            assert "страниц" in (doc.error or "")
        finally:
            db.delete(doc)
            db.commit()
            db.close()

    def test_docx_over_chars_limit_ends_in_error(self, tmp_path, monkeypatch):
        monkeypatch.setattr(get_settings(), "max_doc_chars", 1000)
        from app.core.ingestion import ingest_document
        from app.db.session import SessionLocal

        db = SessionLocal()
        doc = _new_document(db, "long.docx", DOCX_MIME)
        path = tmp_path / "long.docx"
        path.write_bytes(_docx_bytes("слово " * 500))  # 3000 символов
        try:
            ingest_document(db, doc, path)
            assert doc.status == "error"
            assert "символ" in (doc.error or "")
        finally:
            db.delete(doc)
            db.commit()
            db.close()


class TestErrorWithoutInternalPaths:
    def test_generic_error_hides_exception_payload_but_logs_it(
        self, tmp_path, monkeypatch, caplog,
    ):
        from app.core import ingestion
        from app.db.session import SessionLocal

        def boom(path, content_type):
            raise RuntimeError(f"/secret/abs/{path.name} exploded")

        monkeypatch.setattr(ingestion, "parse_document", boom)
        db = SessionLocal()
        doc = _new_document(db, "boom.pdf", "application/pdf")
        try:
            with caplog.at_level(logging.ERROR, logger="app.ingestion"):
                ingestion.ingest_document(db, doc, tmp_path / "boom.pdf")

            assert doc.status == "error"
            assert "/secret/" not in (doc.error or "")
            assert doc.error == "Ошибка обработки: RuntimeError"
            # Полный traceback — в лог сервера, а не пользователю.
            logged = [r for r in caplog.records if "ingest failed" in r.getMessage()]
            assert logged and logged[0].exc_info is not None
        finally:
            db.delete(doc)
            db.commit()
            db.close()
