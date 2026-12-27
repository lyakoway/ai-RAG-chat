"""Common parsing types + dispatch by content type / extension."""
from __future__ import annotations

import zipfile
from dataclasses import dataclass
from pathlib import Path


@dataclass
class PageSegment:
    """A logical page/section of a document.

    `page` is a 1-based number used for citations. `label` is an optional
    human label (e.g. an Excel sheet name) shown alongside the page.
    """

    page: int
    text: str
    label: str | None = None


class ParseError(Exception):
    pass


def _check_unpacked_size(path: Path, limit_mb: int) -> None:
    """docx/xlsx — это zip-архивы: суммарный размер членов проверяется ДО
    распаковки, чтобы архивная бомба не дошла до парсера."""
    try:
        with zipfile.ZipFile(path) as archive:
            total = sum(info.file_size for info in archive.infolist())
    except zipfile.BadZipFile as exc:
        raise ParseError(
            f"Файл повреждён или не является документом Word/Excel: {path.name}"
        ) from exc
    if total > limit_mb * 1024 * 1024:
        raise ParseError(
            f"Распакованный размер файла {round(total / (1024 * 1024))} МБ "
            f"превышает лимит {limit_mb} МБ"
        )


def parse_document(path: Path, content_type: str) -> list[PageSegment]:
    from app.config import get_settings
    from app.parsers import docx_parser, pdf_parser, xlsx_parser

    ext = path.suffix.lower()
    if ext in {".docx", ".xlsx"}:
        _check_unpacked_size(path, get_settings().max_unpacked_mb)
    if ext == ".pdf" or content_type == "application/pdf":
        return pdf_parser.parse(path)
    if ext in {".docx", ".doc"} or "word" in content_type:
        return docx_parser.parse(path)
    if ext in {".xlsx", ".xls"} or "sheet" in content_type or "excel" in content_type:
        return xlsx_parser.parse(path)
    raise ParseError(f"Неподдерживаемый тип файла: {ext or content_type}")


def page_count(segments: list[PageSegment]) -> int:
    return max((s.page for s in segments), default=0)
