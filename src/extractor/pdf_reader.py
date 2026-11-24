"""Step 1: read the PDF — find exercise sections and get their text."""

import re
from pathlib import Path

import pymupdf

from extractor.models import Section

# Table-of-contents titles that mark an exercise section.
EXERCISE_SECTION_TITLES = re.compile(
    r"review questions|^practice test \d+$|^exercises?$|^problems?$|ejercicios|problemas",
    re.IGNORECASE,
)

# Titles of answer/solution sections (also used to exclude them from the exercises).
ANSWER_SECTION_TITLES = re.compile(r"solutions?|answers?|soluciones|respuestas", re.IGNORECASE)


def find_exercise_sections(pdf_path: Path) -> list[Section]:
    """Sections that contain exercises (e.g. "Chapter 3 Review Questions", "Practice Test 1")."""
    return _find_sections(
        pdf_path,
        keep=lambda title: bool(EXERCISE_SECTION_TITLES.search(title)) and not ANSWER_SECTION_TITLES.search(title),
    )


def find_answer_sections(pdf_path: Path) -> list[Section]:
    """Sections that contain answers (e.g. "Solutions to Chapter Review Questions")."""
    return _find_sections(pdf_path, keep=lambda title: bool(ANSWER_SECTION_TITLES.search(title)))


def _find_sections(pdf_path: Path, keep) -> list[Section]:
    """Use the PDF's table of contents (bookmarks) to locate sections whose title passes `keep`.

    A section runs from its bookmark's page until the page before the next bookmark.
    """
    with pymupdf.open(pdf_path) as doc:
        toc = doc.get_toc()  # list of [level, title, page]
        page_count = doc.page_count

    sections = []
    for i, (_level, title, page) in enumerate(toc):
        if not keep(title.strip()):
            continue
        next_page = toc[i + 1][2] if i + 1 < len(toc) else page_count + 1
        end_page = max(page, next_page - 1)
        sections.append(Section(title=title.strip(), start_page=page, end_page=end_page))
    return sections


def read_pages(pdf_path: Path, start_page: int, end_page: int) -> list[tuple[int, str]]:
    """Return [(page_number, text), ...] for an inclusive, 1-based page range."""
    with pymupdf.open(pdf_path) as doc:
        return [(n, doc[n - 1].get_text()) for n in range(start_page, end_page + 1)]


def has_text(pdf_path: Path, sample_pages: int = 20) -> bool:
    """Quick check: does the PDF contain real text (not just scanned images)?"""
    with pymupdf.open(pdf_path) as doc:
        return any(doc[i].get_text().strip() for i in range(min(sample_pages, doc.page_count)))
