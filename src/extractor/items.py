"""Items of a free-response question: "(a) ...", "(b) ...", "(c) ..." (e.g. AP Section II).

Each item can belong to its own unit and topic, so the viewer checks them one by one ("items_checked")
and the categorizer predicts them one by one ("items"). An item starts at a line beginning with the
next letter in order ("(a)", then "(b)"...): "(i)" after "(b)" is a sub-item (roman numeral), not item (i).
A question with fewer than two items, or with options (multiple choice), is not split.

Works on Exercise objects and on the dicts of a results .json.
"""

import re

ITEM_LINE = re.compile(r"(?m)^\(([a-z])\)")


def _get(exercise, key: str, default=""):
    return exercise.get(key, default) if isinstance(exercise, dict) else getattr(exercise, key, default)


def question_text(exercise) -> str:
    """The question as checked by hand (the corrected statement, if any), else as extracted."""
    return (_get(exercise, "statement_fixed", {}) or {}).get("text") or _get(exercise, "text", "")


def _starts(text: str) -> list[tuple[str, int]]:
    """(letter, position) of each item start, in order."""
    starts: list[tuple[str, int]] = []
    for m in ITEM_LINE.finditer(text):
        if m.group(1) == chr(ord("a") + len(starts)):
            starts.append((m.group(1), m.start()))
    return starts


def _split(text: str, letters: list[str] | None = None) -> tuple[str, dict[str, str]]:
    starts = _starts(text)
    if letters is not None:
        starts = [(letter, pos) for letter, pos in starts if letter in letters]
    parts = {}
    for k, (letter, pos) in enumerate(starts):
        end = starts[k + 1][1] if k + 1 < len(starts) else len(text)
        parts[letter] = text[pos:end].strip()
    stem = text[:starts[0][1]].strip() if starts else text.strip()
    return stem, parts


def item_letters(exercise) -> list[str]:
    """["a", "b", "c"...] for a free-response question split into items; [] otherwise."""
    if _get(exercise, "choices", {}):
        return []
    letters = [letter for letter, _ in _starts(question_text(exercise))]
    return letters if len(letters) >= 2 else []


def split_question(exercise) -> tuple[str, dict[str, str]]:
    """(stem, {"a": "(a) Find ...", "b": ...}): the shared introduction and each item's text."""
    return _split(question_text(exercise))


def split_explanation(exercise, letters: list[str]) -> dict[str, str]:
    """{"a": "(a) ... solution of (a)", ...}: the explanation cut at the same item letters (the books
    repeat each item before its solution). Items not found in the explanation are missing."""
    explanation = (_get(exercise, "explanation_fixed", {}) or {}).get("explanation") or _get(exercise, "explanation", "")
    return _split(explanation, letters)[1]


def item_text(stem: str, item: str) -> str:
    """What the model sees for one item: the shared introduction, then the item."""
    return f"{stem}\n{item}".strip()
