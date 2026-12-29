"""Детерминированный генератор нерелевантных документов (Stage 11, scale-прогоны).

Дистракторы — реалистичные RU/EN тексты на темы, не пересекающиеся с демо-
корпусом (не lorem ipsum: BM25 должен получать «жирные» осмысленные слова,
dense — правдоподобно далёкие темы). BANNED_TERMS — числа и темы демо-корпуса:
дистрактор, случайно содержащий факт корпуса, перестаёт быть нерелевантным.

Числа проверяются как целые токены («45» не ловится маркером «5»), темы —
как подстроки («тарифы» ловится маркером «тариф»).
"""
from __future__ import annotations

import random
import re
from pathlib import Path

_WORD_RE = re.compile(r"\w+", re.UNICODE)

BANNED_TERMS = {
    # числа/факты демо-корпуса — те же, что corpus_facts теста 10A.3
    "3", "8", "28", "14", "990", "2990", "9990", "3000", "50", "30", "20",
    "11:00", "16:00", "5",
    # темы демо-корпуса
    "отпуск", "тариф", "компенсация",
}

# Темы заведомо вне демо-корпуса (политика удалённой работы, тарифы, руководство
# по импорту/экспорту данных). Числа в шаблонах — только не из BANNED_TERMS.
_TOPICS_RU = [
    ("Уход за комнатными растениями", "ботаник Ольга Крамер"),
    ("История пригородных железных дорог", "краевед Пётр Ильин"),
    ("Основы домашнего аквариума", "ихтиолог Марина Ветрова"),
    ("Гончарное дело для начинающих", "мастер Артём Зорин"),
    ("Наблюдение за птицами в городе", "орнитолог Дарья Китова"),
    ("Кулинарные техники томления", "шеф Лука Прохоров"),
]
_TOPICS_EN = [
    ("Deep-sea exploration vessels", "marine researcher E. Calloway"),
    ("Amateur astronomy without a telescope", "science writer R. Okafor"),
    ("Restoring vintage bicycles", "workshop keeper T. Aldana"),
    ("The ecology of urban beehives", "apiarist M. Lindqvist"),
    ("Alpine hiking trail etiquette", "mountain guide S. Ferreira"),
    ("Traditional bookbinding methods", "book conservator H. Yilmaz"),
]

_SENTENCES_RU = [
    "Материал собран по заметкам участников кружка при районной библиотеке.",
    "Практика показывает, что медленный ритм работы даёт более предсказуемый результат.",
    "Отдельная глава посвящена ошибкам новичков и способам их избегать.",
    "Инструменты описаны так, чтобы их можно было заменить подручными.",
    "Авторы рекомендуют вести дневник наблюдений без пропусков.",
    "Иллюстрации условны: важнее повторить последовательность действий.",
    "Для чтения достаточно вечера и блокнота, специальная подготовка не нужна.",
    "Глоссарий терминов составлен по просьбе первых читателей рукописи.",
]
_SENTENCES_EN = [
    "The notes grew out of a community workshop series held on weekends.",
    "Practice suggests that a slow, deliberate pace yields steadier results.",
    "A separate chapter covers beginner mistakes and ways to avoid them.",
    "Every tool mentioned can be swapped for an ordinary household item.",
    "Readers are encouraged to keep a journal and review it monthly.",
    "The sketches are schematic; the sequence of steps matters more.",
    "No special background is required to follow the described routine.",
    "The glossary was added after early readers asked for shared vocabulary.",
]

# Нумерация словами/римскими цифрами: арабские «Раздел 3»/«выпуск 20» сами
# попали бы в BANNED_TERMS (это корпусные числа).
_SECTION_RU = ["первый", "второй", "третий"]
_SECTION_EN = ["one", "two", "three"]
_ROMAN = ["I", "II", "III", "IV", "V", "VI", "VII", "VIII", "IX", "X",
          "XI", "XII", "XIII", "XIV", "XV", "XVI", "XVII", "XVIII", "XIX", "XX"]


def contains_banned(text: str) -> bool:
    """True, если текст содержит запрещённый термин (числа — целым токеном,
    темы и время — подстрокой в нижнем регистре)."""
    low = text.lower()
    tokens = set(_WORD_RE.findall(low))
    for term in BANNED_TERMS:
        if term.isdigit():
            if term in tokens:
                return True
        elif term in low:
            return True
    return False


def _fill_paragraph(rng: random.Random, templates: list[str], target_chars: int,
                    prefix: str) -> str:
    parts: list[str] = [prefix]
    size = len(prefix)
    while size < target_chars:
        sentence = rng.choice(templates)
        parts.append(sentence)
        size += len(sentence) + 1
    return " ".join(parts)


def make_distractor_docs(n: int, seed: int, out_dir: Path) -> list[Path]:
    """Создаёт n детерминированных docx-дистракторов (3 абзаца по ~1700 символов).

    Одинаковый seed — одинаковые тексты; разный seed — разные. Файлы
    перезаписываются. Возвращает пути в порядке создания.
    """
    from docx import Document

    out_dir.mkdir(parents=True, exist_ok=True)
    rng = random.Random(seed)
    paths: list[Path] = []
    for i in range(n):
        roman = _ROMAN[i % len(_ROMAN)]
        if i % 2 == 0:
            title, author = _TOPICS_RU[(i // 2) % len(_TOPICS_RU)]
            templates = _SENTENCES_RU
            sections = _SECTION_RU
            issue = f"том {roman}"
        else:
            title, author = _TOPICS_EN[(i // 2) % len(_TOPICS_EN)]
            templates = _SENTENCES_EN
            sections = _SECTION_EN
            issue = f"volume {roman}"

        document = Document()
        document.add_heading(f"{title} — {issue}", 0)
        document.add_paragraph(f"Составитель: {author}.")
        for para, section in enumerate(sections):
            document.add_paragraph(
                _fill_paragraph(rng, templates, target_chars=1700,
                                prefix=f"Раздел {section}. {title}."))
        path = out_dir / f"distractor_{i:04d}.docx"
        document.save(str(path))
        paths.append(path)
    return paths
