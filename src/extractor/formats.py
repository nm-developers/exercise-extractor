"""Book formats: one set of reading rules per page layout.

Publishers (and sometimes editions of the same book) lay out their exercises differently: "12." and
"(A)" in one book, a numbered box with "Mark for Review" and circled letters in another. Each layout is a
BookFormat; a fix for one layout lives in its own format and cannot break books of another one.

Which format a book uses, in this order:
1. --format NAME on the command line;
2. the "Format" column of the "book_names" sheet in raw_data/AP_Reference_Database.xlsx (by book name);
3. automatic: a format whose `name_pattern` matches the book's file name (e.g. "Barron's");
4. automatic: each format with a `detect` rule scores a few pages of the book; the best score wins;
5. otherwise "standard" (the rules used for every book so far).

To support a new layout: add a BookFormat to FORMATS (and, if it can be recognized, its `detect` rule),
then write its name in the "Format" column of the books that use it.
"""

import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Callable

REFERENCE = Path("raw_data") / "AP_Reference_Database.xlsx"
SAMPLE_PAGES = 6               # pages of the exercise sections looked at by `detect`


@dataclass(frozen=True)
class BookFormat:
    name: str
    description: str
    reader: str = "default"                   # "default": pdf_reader / MinerU (--pdf-mineru...) / EPUB;
                                              # "digital-cards": digital_reader.py (digital PDFs only)
    mineru_parse_mode: str = "ocr"            # how MinerU reads a page: "ocr" (the page image) or "txt"
    skip_section_titles: re.Pattern | None = None   # table-of-contents titles that are not exercises
    detect: Callable[[str], float] | None = None    # sample text -> score (0: not this format)
    name_pattern: re.Pattern | None = None          # book file names that use this format
    spoken_formulas: bool = False             # EPUB formula images: alt text = formula read aloud (--epub-formulas)
    answers_after_section: bool = False       # untitled "Answer Explanations" sections: the answers of the
                                              # exercise section just before them in the table of contents
    answer_letter_without_space: bool = False # answers written "1.(A)Use the..." (no space after the letter)
    answers_skip_numbers: bool = False        # answers may skip questions and follow the exam's name ("BC 5.")
    same_question_answers: bool = False       # a question without an answer gets the answer of the identical
                                              # question in another section ("identical to the AB test")
    drop_review_notes: bool = False           # remove "(Review Chapter 6)" notes from the explanations
    shared_context: re.Pattern | None = None  # how a text shared by several questions starts (besides
                                              # "Questions 5 and 6 refer to..."); groups: first, last question


STANDARD = BookFormat(
    name="standard",
    description='Numbered questions ("12.") with lettered options ("(A)"): Princeton Review up to 2023, '
                "most books so far",
)

TPR_DIGITAL = BookFormat(
    name="TPR-digital",
    description='Digital-exam layout: each question is a card (number in a black box, "Mark for Review", '
                "options in boxes with circled letters), often two columns per page: Princeton Review 2025+",
    reader="digital-cards",
    skip_section_titles=re.compile(r"\brubrics?\b", re.IGNORECASE),      # "Free-Response Questions Grading Rubrics"
    detect=lambda text: float(text.count("Mark for Review")) if text.count("Mark for Review") >= 3 else 0.0,
)

BARRONS = BookFormat(
    name="barrons",
    description='Barron\'s (EPUB): formula images whose alt text reads the formula aloud ("start fraction '
                'numerator..."; 2026+), answers under "Answer Explanations" right after each test, '
                'written "1.(A)Use..." (the "(Review Chapter N)" notes are removed)',
    name_pattern=re.compile(r"\bbarron", re.IGNORECASE),
    spoken_formulas=True,
    answers_after_section=True,
    answer_letter_without_space=True,
    answers_skip_numbers=True,
    same_question_answers=True,
    drop_review_notes=True,
    shared_context=re.compile(r"^questions?\s+(\d+)\s*(?:and|-|–|through|to)\s*(\d+)\s*[.:]\s+\S", re.IGNORECASE),
)

FORMATS: dict[str, BookFormat] = {f.name: f for f in [STANDARD, TPR_DIGITAL, BARRONS]}


@lru_cache(maxsize=4)
def _formats_in_workbook(path: str, mtime: float) -> dict[str, str]:
    """{book name: format name} from the "Format" column of the "book_names" sheet."""
    found = {}
    try:
        from openpyxl import load_workbook
        workbook = load_workbook(path, read_only=True, data_only=True)
        if "book_names" in workbook.sheetnames:
            rows = list(workbook["book_names"].iter_rows(values_only=True))
            header = [str(c).strip() if c else "" for c in rows[0]] if rows else []
            if "Book Name" in header and "Format" in header:
                n, f = header.index("Book Name"), header.index("Format")
                for row in rows[1:]:
                    if row and len(row) > max(n, f) and row[n] and row[f]:
                        found[str(row[n]).strip()] = str(row[f]).strip()
        workbook.close()
    except Exception:
        pass                                   # no workbook / openpyxl: no formats set by hand
    return found


def format_in_workbook(book_name: str, reference: Path = REFERENCE) -> str:
    path = Path(reference)
    if not path.is_file():
        return ""
    return _formats_in_workbook(str(path.resolve()), path.stat().st_mtime).get(book_name.strip(), "")


def _detected(sample_text: str) -> BookFormat | None:
    scores = [(f.detect(sample_text), f) for f in FORMATS.values() if f.detect]
    scores = [(score, f) for score, f in scores if score > 0]
    return max(scores, key=lambda pair: pair[0])[1] if scores else None


def choose_format(book_name: str, chosen: str | None = None, sample_text: str = "",
                  reference: Path = REFERENCE) -> tuple[BookFormat, str]:
    """(format, why it was chosen) for a book. `chosen`: the --format option ("auto" or None: not given)."""
    if chosen and chosen != "auto":
        return FORMATS[chosen], "--format"
    in_workbook = format_in_workbook(book_name, reference)
    if in_workbook:
        if in_workbook in FORMATS:
            return FORMATS[in_workbook], f"{Path(reference).name}"
        print(f"   ⚠ Unknown format \"{in_workbook}\" in {Path(reference).name} (known: {', '.join(FORMATS)})")
    by_name = next((f for f in FORMATS.values() if f.name_pattern and f.name_pattern.search(book_name)), None)
    if by_name:
        return by_name, "recognized from the book's name"
    detected = _detected(sample_text) if sample_text else None
    if detected:
        return detected, "detected automatically"
    return STANDARD, "default"
