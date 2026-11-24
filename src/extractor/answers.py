"""Extract answers/solutions and attach them to the exercises.

The solution pages use the same layout as the questions ("1.", "2." ... inside
"Section I" / "Section II"), so the normal exercise parser is reused to read them.
"""

import re

from extractor.models import Section
from extractor.parser import parse_section

# "CHAPTER 3: THERMODYNAMICS REVIEW QUESTIONS" — starts the solutions of one chapter.
CHAPTER_HEADING = re.compile(r"^chapter\s+(\d+)\s*:", re.IGNORECASE)

# "Chapter 3 Review Questions", "Practice Test 1: Answers..." -> ("chapter", 3), ("practice test", 1)
GROUP_IN_TITLE = re.compile(r"(chapter|practice test)\s+(\d+)", re.IGNORECASE)

# Roman numeral of a part heading ("Section II: Free Response" -> "ii").
PART_NUMERAL = re.compile(r"section\s+(i{1,3}|iv|v)\b", re.IGNORECASE)

# The correct option of a multiple-choice answer, alone on the first line.
ANSWER_LETTER = re.compile(r"^([A-E])(?:\s+(.*))?$", re.DOTALL)

GroupKey = tuple[str, int]               # e.g. ("chapter", 3) or ("practice test", 1)
AnswerKey = tuple[str, int]              # (part numeral, exercise number), e.g. ("i", 4)
Answers = dict[GroupKey, dict[AnswerKey, tuple[str, str]]]   # -> (answer letter, explanation)


def group_key(title: str) -> GroupKey | None:
    """Which chapter/test a section title refers to."""
    m = GROUP_IN_TITLE.search(title)
    return (m.group(1).lower(), int(m.group(2))) if m else None


def part_numeral(part: str) -> str:
    m = PART_NUMERAL.search(part or "")
    return m.group(1).lower() if m else ""


def parse_answers(pages: list[tuple[int, str]], title: str) -> Answers:
    """Read one answer section. It may contain several chapters (split by CHAPTER headings)."""
    answers: Answers = {}
    for key, chunk in _split_by_chapter(pages, default=group_key(title)):
        if key is None:
            continue
        for item in parse_section(chunk):
            letter, explanation = _split_letter(item.text)
            # Explanation lines that started with "(A)", "(B)"... were read as choices: put them back.
            for opt, text in item.choices.items():
                explanation += f"\n({opt}) {text}"
            answers.setdefault(key, {})[(part_numeral(item.part), item.number)] = (letter, explanation.strip())
    return answers


def attach_answers(sections: list[Section], answers: Answers) -> int:
    """Copy answers into the matching exercises. Returns how many exercises got an answer."""
    matched = 0
    for section in sections:
        group = answers.get(group_key(section.title), {})
        for ex in section.exercises:
            found = group.get((part_numeral(ex.part), ex.number))
            if found:
                ex.answer, ex.explanation = found
                matched += 1
    return matched


def _split_by_chapter(pages: list[tuple[int, str]], default: GroupKey | None):
    """Yield (group_key, pages) chunks, cutting at every "CHAPTER N:" heading line."""
    chunks: list[tuple[GroupKey | None, list[tuple[int, str]]]] = [(default, [])]
    for page_number, text in pages:
        buffer: list[str] = []
        for line in text.splitlines():
            m = CHAPTER_HEADING.match(line.strip())
            if m:
                if buffer:
                    chunks[-1][1].append((page_number, "\n".join(buffer)))
                    buffer = []
                chunks.append((("chapter", int(m.group(1))), []))
            buffer.append(line)
        if buffer:
            chunks[-1][1].append((page_number, "\n".join(buffer)))
    return [(key, chunk) for key, chunk in chunks if chunk]


def _split_letter(text: str) -> tuple[str, str]:
    """"B\nBecause the average..." -> ("B", "Because the average...")."""
    first, _, rest = text.partition("\n")
    m = ANSWER_LETTER.match(first.strip())
    if m:
        explanation = " ".join(filter(None, [m.group(2), rest]))
        return m.group(1), explanation
    return "", text
