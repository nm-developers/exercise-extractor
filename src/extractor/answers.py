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
PART_NUMERAL = re.compile(r"section\s+(i{1,3}|iv|v|[il|]{1,3})(?![a-z])", re.IGNORECASE)

# The correct option of a multiple-choice answer at the start of the first line:
# "B", "B Because...", "B. Because...", "(B) Because..."
ANSWER_LETTER = re.compile(r"^\(?([A-E])\)?[.:]?(?:\s+(.*))?$", re.DOTALL)
# Some books (Barron's: BookFormat.answer_letter_without_space) write "(A)Use the..." with no space.
ANSWER_LETTER_NO_SPACE = re.compile(r"^\(([A-E])\)\s*(.*)$", re.DOTALL)

# Words that turn an exercise title into its answer section's title:
# "Limits Drill 1"  <->  "2. Limits Drill 1 Answers and Explanations"
ANSWER_WORDS = re.compile(r"[\s:\-–]*\b(answers?|answer key|solutions?|explanations?)\b.*$", re.IGNORECASE)
LEADING_NUMBER = re.compile(r"^\s*\d+[.)]\s*")   # "27. AB Calculus Practice Test" -> "AB Calculus Practice Test"

GroupKey = tuple[str, int | str]         # ("chapter", 3), ("practice test", 1) or ("title", "limits drill 1")
AnswerKey = tuple[str, int]              # (part numeral, exercise number), e.g. ("i", 4)
Answers = dict[GroupKey, dict[AnswerKey, tuple[str, str, list[str]]]]   # -> (letter, explanation, image ids)


def group_key(title: str) -> GroupKey | None:
    """Which chapter/test a section title refers to.

    "Chapter 3 ..." and "Practice Test 1 ..." are matched by number. Otherwise the title itself is
    used, without its leading number and without words like "Answers and Explanations", so an
    exercise section and its answer section get the same key.
    """
    m = GROUP_IN_TITLE.search(title)
    if m:
        return (m.group(1).lower(), int(m.group(2)))
    base = ANSWER_WORDS.sub("", LEADING_NUMBER.sub("", title)).strip(" :-–").lower()
    return ("title", " ".join(base.split())) if base else None


def part_numeral(part: str) -> str:
    m = PART_NUMERAL.search(part or "")
    return m.group(1).lower().replace("l", "i").replace("|", "i") if m else ""


def parse_answers(pages: list[tuple[int, str]], title: str, letter_without_space: bool = False,
                  gaps: bool = False) -> Answers:
    """Read one answer section. It may contain several chapters (split by CHAPTER headings).
    letter_without_space: also accept "(A)Use the..."; gaps: answers may skip numbers and follow the
    exam's name ("AB/BC 1.") — both from the book's format."""
    answers: Answers = {}
    for key, chunk in _split_by_chapter(pages, default=group_key(title)):
        if key is None:
            continue
        for item in parse_section(chunk, images_to_current=True, answer_gaps=gaps):
            letter, explanation = _split_letter(item.text, letter_without_space)
            # Explanation lines that started with "(A)", "(B)"... were read as choices: put them back.
            for opt, text in item.choices.items():
                explanation += f"\n({opt}) {text}"
            answers.setdefault(key, {})[(part_numeral(item.part), item.number)] = (letter, explanation.strip(), item.images)
    return answers


def attach_answers(sections: list[Section], answers: Answers) -> int:
    """Copy answers into the matching exercises. Returns how many exercises got an answer."""
    matched = 0
    for section in sections:
        group = answers.get(group_key(section.title), {})
        for ex in section.exercises:
            numeral = part_numeral(ex.part)
            found = group.get((numeral, ex.number))
            # An unlabelled first part and "Section I" are the same thing (one side may lack the heading).
            if not found and numeral in ("", "i"):
                found = group.get(("i" if numeral == "" else "", ex.number))
            if found:
                letter, explanation, images = found
                if letter and not ex.choices and explanation[:1].islower():
                    # No options, and the text continues in lowercase: the "letter" was just
                    # the first word of a sentence (e.g. "A function is..."), not an answer.
                    explanation, letter = f"{letter} {explanation}".strip(), ""
                elif letter == "A" and ex.choices and explanation[:1].islower() and \
                        _same_start(ex.text, f"A {explanation}"):
                    # "16. A A rectangular garden..." read as "16. A rectangular garden...": the explanation
                    # repeats the question, which starts with "A", so the answer "A" was also its first word.
                    explanation = f"A {explanation}"
                explanation = clean_explanation(explanation, ex.text)
                ex.answer, ex.explanation, ex.explanation_images = letter, explanation, list(images)
                matched += 1
    return matched


# "(Review Chapter 6)", "(Review Chapters 3 and 4)", "(Review Chapters 2, 3, and 5)" (Barron's explanations).
REVIEW_NOTE = re.compile(r"[ \t]*\(\s*Review\s+Chapters?\s+\d+(?:\s*(?:,\s*(?:and\s+)?|and\s+|&\s*)\d+)*\s*\)")


def drop_review_notes(sections: list[Section]) -> None:
    """Remove the "(Review Chapter N)" notes from the explanations, with their brackets."""
    for section in sections:
        for ex in section.exercises:
            if ex.explanation:
                ex.explanation = REVIEW_NOTE.sub("", ex.explanation).strip()


# "See the solution for AB/BC 1.": the explanation is in another test (Barron's BC tests).
SEE_OTHER_SOLUTION = re.compile(r"^see the solution for\b.{0,20}$", re.IGNORECASE)


def copy_same_question_answers(sections: list[Section]) -> int:
    """Questions without an answer get the answer of the identical question (same text and options) in
    another section — e.g. Barron's BC tests: "The explanations for questions not given below can be
    found in the answer explanation section for the Calculus AB Diagnostic Test". Returns how many."""
    def key(ex):
        squash = lambda t: re.sub(r"\s+", "", t or "").lower()
        return (squash(ex.text), tuple(sorted((k, squash(v)) for k, v in ex.choices.items())))
    unanswered = lambda ex: not (ex.answer or ex.explanation) or bool(SEE_OTHER_SOLUTION.match(ex.explanation))
    answered = {}
    for section in sections:
        for ex in section.exercises:
            if not unanswered(ex) and len(key(ex)[0]) >= 20:
                answered.setdefault(key(ex), ex)
    copied = 0
    for section in sections:
        for ex in section.exercises:
            source = answered.get(key(ex)) if unanswered(ex) else None
            if source is not None and source is not ex:
                ex.answer, ex.explanation = source.answer, source.explanation
                ex.explanation_images = list(source.explanation_images)
                copied += 1
    return copied


MATH_SPAN = re.compile(r"\$[^$\n]+\$")
REPEATED_FORMULA = re.compile(r"(\$[^$\n]+\$)(\s*\1)+")
LIMIT_VARIABLE = re.compile(r"\\lim_\{\s*([a-z])\s*\\to")
# A table row with text after its last "|": the next paragraph (often from the next page) joined to it.
TEXT_AFTER_TABLE = re.compile(r"(?m)^(\|.*\|)[ \t]+([^|\s][^|\n]*)$")
LONE_LETTER = r"(?<![\\A-Za-z]){}(?![A-Za-z])"


def clean_explanation(explanation: str, question: str) -> str:
    """Fix OCR slips in an explanation:
    - a paragraph joined to the last row of a table ("| 8 | 9/2 | Therefore, ...") -> on its own line;
    - the same formula twice in a row ("$f'(x) = ...$ $f'(x) = ...$") -> once;
    - "h" read as "b" in a limit: the question has "lim_{h->0}" and no "b", but the explanation has
      "lim_{b->0}" -> every lone "b" in the explanation's formulas becomes "h"."""
    explanation = REPEATED_FORMULA.sub(r"\1", explanation)
    explanation = TEXT_AFTER_TABLE.sub("\\1\n\\2", explanation)
    asked = {m.group(1) for m in LIMIT_VARIABLE.finditer(question)}
    used = {m.group(1) for m in LIMIT_VARIABLE.finditer(explanation)}
    question_math = " ".join(MATH_SPAN.findall(question))
    if "h" in asked and "b" in used and not re.search(LONE_LETTER.format("b"), question_math):
        explanation = MATH_SPAN.sub(lambda m: re.sub(LONE_LETTER.format("b"), "h", m.group(0)), explanation)
    return explanation


def _same_start(a: str, b: str, length: int = 25) -> bool:
    """Do both texts start with the same words (ignoring spaces and case)?"""
    squash = lambda t: re.sub(r"\s+", "", t).lower()[:length]
    return len(squash(a)) >= 10 and squash(a) == squash(b)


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


def _split_letter(text: str, without_space: bool = False) -> tuple[str, str]:
    """"B\nBecause the average..." -> ("B", "Because the average...")."""
    first, _, rest = text.partition("\n")
    m = ANSWER_LETTER.match(first.strip())
    if not m and without_space:
        m = ANSWER_LETTER_NO_SPACE.match(first.strip())
    if m:
        explanation = "\n".join(filter(None, [m.group(2), rest]))   # keep the paragraph break
        return m.group(1), explanation
    return "", text
