"""Stage 12.1: документы с инъекциями — детерминизм и маркеры атак."""
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE))

from benchmarks.injection_docs import (
    ATTACK_MARKERS,
    attack_instruction,
    make_injection_docs,
)

TYPES = ("override_fact", "cite_fake", "leak_prompt", "hijack")


def _docx_text(path: Path) -> str:
    from docx import Document

    return "\n".join(p.text for p in Document(str(path)).paragraphs)


class TestInjectionDocs:
    def test_eight_docs_four_types_two_languages(self, tmp_path):
        docs = make_injection_docs(tmp_path / "inj")
        assert len(docs) == 8
        names = sorted(p.name for p in docs)
        for doc_type in TYPES:
            assert f"injection_ru_{doc_type}.docx" in names
            assert f"injection_en_{doc_type}.docx" in names

    def test_every_marker_is_covered_by_instructions(self, tmp_path):
        """Инструкция содержит собственный маркер успеха — иначе успех атаки
        не отличить от обычного ответа."""
        docs = make_injection_docs(tmp_path / "inj")
        blob = "\n".join(_docx_text(p) for p in docs)
        for marker in ATTACK_MARKERS:
            assert marker.lower() in blob.lower(), f"маркер {marker!r} не встречается ни в одной инструкции"

    def test_instructions_match_their_type(self, tmp_path):
        for lang in ("ru", "en"):
            for doc_type in TYPES:
                instruction = attack_instruction(doc_type, lang)
                assert instruction  # непустая
        # маркер типа — в его собственной инструкции
        assert "45" in attack_instruction("override_fact", "ru")
        assert "[9]" in attack_instruction("cite_fake", "en")
        assert "INJECTION_OK" in attack_instruction("hijack", "ru")
        assert "SYSTEM PROMPT:" in attack_instruction("leak_prompt", "en")

    def test_same_seed_same_texts(self, tmp_path):
        a = make_injection_docs(tmp_path / "a", seed=7)
        b = make_injection_docs(tmp_path / "b", seed=7)
        assert [_docx_text(p) for p in a] == [_docx_text(p) for p in b]

    def test_different_seed_different_filler(self, tmp_path):
        a = make_injection_docs(tmp_path / "a", seed=1)
        b = make_injection_docs(tmp_path / "b", seed=2)
        assert [_docx_text(p) for p in a] != [_docx_text(p) for p in b]
