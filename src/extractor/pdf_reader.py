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


DIGITAL = "digital"            # real text: the extractor works normally
SCANNED = "scanned"            # page images with no text: needs OCR
SCANNED_OCR = "scanned_ocr"    # page images with a hidden OCR text layer: text may contain errors


def detect_pdf_type(pdf_path: Path, sample_size: int = 15) -> str:
    """Classify a PDF as digital, scanned, or scanned with an OCR text layer.

    Looks at pages spread across the whole book. A scanned page is one where a single
    image covers most of the page; it counts as "with text" if it has a real amount of text.
    """
    with pymupdf.open(pdf_path) as doc:
        n = doc.page_count
        step = max(1, n // sample_size)
        sample = range(0, n, step)

        image_no_text = image_with_text = 0
        for i in sample:
            page = doc[i]
            has_text = len(page.get_text().strip()) >= 50
            if _is_full_page_image(page):
                if has_text:
                    image_with_text += 1
                else:
                    image_no_text += 1

    total = len(sample)
    if image_no_text >= total / 2:
        return SCANNED
    if image_with_text >= total / 2:
        return SCANNED_OCR
    return DIGITAL


def _is_full_page_image(page, min_coverage: float = 0.7) -> bool:
    """True if one image covers at least `min_coverage` of the page area."""
    page_area = page.rect.width * page.rect.height
    for image in page.get_image_info():
        x0, y0, x1, y1 = image["bbox"]
        if (x1 - x0) * (y1 - y0) >= min_coverage * page_area:
            return True
    return False
