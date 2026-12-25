"""Items of a free-response question: "(a) ...", "(b) ...", "(c) ..." (e.g. AP Section II).

Each item can belong to its own unit and topic, so the viewer checks them one by one ("items_checked")
and the categorizer predicts them one by one ("items"). An item starts at a line beginning with the
next letter in order ("(a)", then "(b)"...): "(i)" after "(b)" is a sub-item (roman numeral), not item (i).
Some books (Princeton Review 2025+) write the items "A. ... B. ... C. ..." inside the text instead: that
style is used only for Section II questions without "(a)" items. Either way the items' keys are
"a", "b", "c"... A question with fewer than two items, or with options (multiple choice), is not split.

Works on Exercise objects and on the dicts of a results .json.
"""

import re
from types import SimpleNamespace

ITEM_LINE = re.compile(r"(?m)^\(([a-z])\)")
# "A. Use a right Riemann sum... B. Does...": a letter that starts a line or follows the end of a sentence
# (". B. Find..."), not one inside an equation ("-15 = -A - B." is not item B)
ITEM_INLINE = re.compile(r"(?:^\s*|(?<=\n)\s*|(?<=[.?!)\]$])\s+)([A-Z])\.\s")
SECTION_TWO = re.compile(r"\bsection\s+ii\b", re.IGNORECASE)
CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")          # e.g. "\x07" left by the PDF after "A."


def _get(exercise, key: str, default=""):
    return exercise.get(key, default) if isinstance(exercise, dict) else getattr(exercise, key, default)


def checked_version(exercise) -> SimpleNamespace:
    """The exercise as checked by hand: context, question and options from the corrected statement
    ("statement_fixed") and the explanation from the corrected one ("explanation_fixed") when they exist,
    else as extracted. What the categorizer reads (a wrongly extracted statement misleads the model)."""
    fixed = _get(exercise, "statement_fixed", {}) or {}
    explanation = (_get(exercise, "explanation_fixed", {}) or {}).get("explanation")
    return SimpleNamespace(
        context=fixed.get("context", _get(exercise, "context", "")) if fixed else _get(exercise, "context", ""),
        text=fixed.get("text") or _get(exercise, "text", ""),
        choices=(fixed.get("choices") if fixed and "choices" in fixed else _get(exercise, "choices", {})) or {},
        explanation=explanation if explanation is not None else _get(exercise, "explanation", ""))


def question_text(exercise) -> str:
    """The question as checked by hand (the corrected statement, if any), else as extracted."""
    return (_get(exercise, "statement_fixed", {}) or {}).get("text") or _get(exercise, "text", "")


def _starts(text: str, inline: bool = False) -> list[tuple[str, int]]:
    """(letter, position) of each item start, in order ("a", "b"...). inline: the "A. ... B. ..." style."""
    starts: list[tuple[str, int]] = []
    for m in (ITEM_INLINE if inline else ITEM_LINE).finditer(text):
        if m.group(1).lower() == chr(ord("a") + len(starts)):
            starts.append((m.group(1).lower(), m.start()))
    return starts


def _inline_style(exercise) -> bool:
    """Items written "A. ... B. ..." (Section II questions without "(a)" items)?"""
    text = question_text(exercise)
    return (len(_starts(text)) < 2 and bool(SECTION_TWO.search(_get(exercise, "part", "") or ""))
            and len(_starts(text, inline=True)) >= 2)


def _split(text: str, letters: list[str] | None = None, inline: bool = False) -> tuple[str, dict[str, str]]:
    text = CONTROL.sub("", text)
    starts = _starts(text, inline)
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
    letters = [letter for letter, _ in _starts(CONTROL.sub("", question_text(exercise)), _inline_style(exercise))]
    return letters if len(letters) >= 2 else []


def split_question(exercise) -> tuple[str, dict[str, str]]:
    """(stem, {"a": "(a) Find ...", "b": ...}): the shared introduction and each item's text."""
    return _split(question_text(exercise), inline=_inline_style(exercise))


def split_explanation(exercise, letters: list[str]) -> dict[str, str]:
    """{"a": "(a) ... solution of (a)", ...}: the explanation cut at the same item letters (the books
    repeat each item before its solution). Items not found in the explanation are missing."""
    explanation = (_get(exercise, "explanation_fixed", {}) or {}).get("explanation") or _get(exercise, "explanation", "")
    if _inline_style(exercise) and len(_starts(explanation)) < 2:
        return _split(explanation, letters, inline=True)[1]      # "A. ... B. ..." in the explanation too
    return _split(explanation, letters)[1]


def extracted_items(exercise) -> tuple[str, dict[str, str], dict[str, str]]:
    """(stem, item texts, item explanations) of the EXTRACTED question and explanation (corrections made
    in the viewer are not used): what the extractor writes into "stem", "item_texts" and
    "item_explanations". ("", {}, {}) for a question that is not split into items."""
    raw = {"text": _get(exercise, "text", ""), "explanation": _get(exercise, "explanation", ""),
           "choices": _get(exercise, "choices", {}), "part": _get(exercise, "part", "")}
    letters = item_letters(raw)
    if not letters:
        return "", {}, {}
    stem, texts = split_question(raw)
    return stem, texts, split_explanation(raw, letters)


def item_label(exercise, letter: str) -> str:
    """How the book writes the item: "(a)", or "A." for the "A. ... B. ..." style."""
    return f"{letter.upper()}." if _inline_style(exercise) else f"({letter})"


def with_item_breaks(exercise, text: str) -> str:
    """For display: each item of the "A. ... B. ..." style on its own line (the text is not changed in
    the file). Other questions are returned as they are."""
    if not _inline_style(exercise):
        return text
    text = CONTROL.sub("", text)
    starts = [pos for _, pos in _starts(text, inline=True)]
    if len(starts) < 2:
        return text
    pieces, last = [], 0
    for pos in starts:
        pieces.append(text[last:pos].rstrip())
        last = pos
    pieces.append(text[last:])
    return "\n\n".join(p for p in pieces if p)


def item_text(stem: str, item: str) -> str:
    """What the model sees for one item: the shared introduction, then the item."""
    return f"{stem}\n{item}".strip()
