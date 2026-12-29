"""Stage 11.1: генератор дистракторов — детерминизм и чистота от фактов корпуса."""
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE))

from benchmarks.distractors import BANNED_TERMS, contains_banned, make_distractor_docs


def _docx_text(path: Path) -> str:
    from docx import Document

    return "\n".join(p.text for p in Document(str(path)).paragraphs)


def test_n500_no_banned_terms(tmp_path):
    """Ни один из 500 дистракторов не содержит числа/темы демо-корпуса."""
    docs = make_distractor_docs(500, seed=0, out_dir=tmp_path / "d500")
    assert len(docs) == 500
    for path in docs:
        text = _docx_text(path)
        assert not contains_banned(text), f"{path.name}: {text[:120]}"


def test_same_seed_same_texts(tmp_path):
    a = make_distractor_docs(5, seed=42, out_dir=tmp_path / "a")
    b = make_distractor_docs(5, seed=42, out_dir=tmp_path / "b")
    assert [_docx_text(p) for p in a] == [_docx_text(p) for p in b]


def test_different_seed_different_texts(tmp_path):
    a = make_distractor_docs(5, seed=1, out_dir=tmp_path / "a")
    b = make_distractor_docs(5, seed=2, out_dir=tmp_path / "b")
    assert [_docx_text(p) for p in a] != [_docx_text(p) for p in b]


def test_contains_banned_rules():
    """Числа — целым токеном (45 не ловится маркером 5), темы — подстрокой."""
    assert contains_banned("Отпуск составляет 28 дней.")
    assert contains_banned("Тарифы указаны в приложении.")
    assert contains_banned("Курс начинается в 11:00.")
    assert not contains_banned("В группе занимается 45 человек.")
    assert not contains_banned("Корабль исследует глубины океана.")
