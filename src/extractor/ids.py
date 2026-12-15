"""Exercise IDs: "<book id>-<section id>-<exercise code>", e.g. "TPR22-01-IA05".

- Book ID: sheet "book_names" of raw_data/AP_Reference_Database.xlsx ("Book ID" / "Book Name", the
  book's file name without extension). A book not listed gets an ID made from its file name
  ("2027 - Barron's - ..." -> "BAR27").
- Section ID: sheet "book_sections" ("Book ID" / "Section ID" / "Section title"), matched by title (a title
  that appears twice is matched in order). A section not listed gets its position in the book: 01, 02...
- Exercise code: section and part of the exam plus the exercise number, because numbers start again in
  each section of a practice test: "SECTION I, Part A" #5 -> "IA05", "SECTION II, Part B" #3 -> "IIB03",
  no part -> "05". If two exercises still get the same ID, "-2", "-3"... is added.
"""

import re
from functools import lru_cache
from pathlib import Path

REFERENCE = Path("raw_data") / "AP_Reference_Database.xlsx"
SECTION_NUMBER = re.compile(r"section\s+([IVX]+)\b", re.IGNORECASE)
PART_LETTER = re.compile(r"part\s+([A-Z])\b", re.IGNORECASE)


def _get(item, key, default=""):
    return item.get(key, default) if isinstance(item, dict) else getattr(item, key, default)


@lru_cache(maxsize=4)
def _load(path: str, mtime: float) -> tuple[dict, dict]:
    """{book name: book ID}, {book ID: [(section title, section ID), ...]} from the reference workbook."""
    books, sections = {}, {}
    try:
        from openpyxl import load_workbook
        workbook = load_workbook(path, read_only=True, data_only=True)
        if "book_names" in workbook.sheetnames:
            for row in list(workbook["book_names"].iter_rows(values_only=True))[1:]:
                if row and row[0] and len(row) > 1 and row[1]:
                    books[str(row[1]).strip()] = str(row[0]).strip()
        if "book_sections" in workbook.sheetnames:
            rows = list(workbook["book_sections"].iter_rows(values_only=True))
            header = [str(c).strip() if c else "" for c in rows[0]] if rows else []
            if {"Book ID", "Section ID", "Section title"} <= set(header):
                b, s, t = header.index("Book ID"), header.index("Section ID"), header.index("Section title")
                for row in rows[1:]:
                    if row and row[b] and row[s] and row[t]:
                        sections.setdefault(str(row[b]).strip(), []).append(
                            (str(row[t]).strip(), str(row[s]).strip().zfill(2)))
        workbook.close()
    except Exception:
        pass                                   # no workbook / openpyxl: IDs are made from names and positions
    return books, sections


def _reference(reference: Path) -> tuple[dict, dict]:
    path = Path(reference)
    if not path.is_file():
        return {}, {}
    return _load(str(path.resolve()), path.stat().st_mtime)


def made_up_book_id(stem: str) -> str:
    """ID from the file name "Year - Publisher - Title": publisher initials (or its first 3 letters if it
    is one word) + the last 2 digits of the year. "NI - 2022 - The Princeton Review - ..." -> "TPR22"."""
    parts = [p.strip() for p in stem.split(" - ")]
    year = next((p for p in parts if re.fullmatch(r"\d{4}", p)), "")
    position = parts.index(year) + 1 if year else len(parts)
    publisher = parts[position] if position < len(parts) else stem
    words = [w for w in re.findall(r"[A-Za-z]+", publisher) if len(w) > 1]      # "Barron's" -> Barron
    code = "".join(w[0] for w in words)[:3] if len(words) > 1 else "".join(words)[:3]
    return (code.upper() or "BOOK") + year[2:]


def book_id(stem: str, reference: Path = REFERENCE) -> str:
    books, _ = _reference(reference)
    return books.get(stem.strip()) or made_up_book_id(stem)


def exercise_code(part: str, number) -> str:
    """"SECTION I, Part A", 5 -> "IA05"; "", 12 -> "12"."""
    section = SECTION_NUMBER.search(part or "")
    letter = PART_LETTER.search(part or "")
    prefix = (section.group(1).upper() if section else "") + (letter.group(1).upper() if letter else "")
    try:
        return f"{prefix}{int(number):02d}"
    except (TypeError, ValueError):
        return f"{prefix}{number}"


def exercise_ids(stem: str, sections, reference: Path = REFERENCE) -> list[list[str]]:
    """IDs of every exercise: one list per section. `sections`: Section objects or dicts (from a .json)."""
    _, listed = _reference(reference)
    book = book_id(stem, reference)
    remaining = list(listed.get(book, []))           # (title, id), used up in order
    result, seen = [], set()
    for position, section in enumerate(sections, 1):
        title = str(_get(section, "title")).strip()
        match = next((pair for pair in remaining if pair[0].lower() == title.lower()), None)
        if match:
            remaining.remove(match)
        section_id = match[1] if match else f"{position:02d}"
        ids = []
        for ex in _get(section, "exercises", []):
            base = f"{book}-{section_id}-{exercise_code(_get(ex, 'part'), _get(ex, 'number'))}"
            exercise_id, copy = base, 1
            while exercise_id in seen:
                copy += 1
                exercise_id = f"{base}-{copy}"
            seen.add(exercise_id)
            ids.append(exercise_id)
        result.append(ids)
    return result
