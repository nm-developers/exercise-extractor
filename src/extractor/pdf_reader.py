"""Step 1: read the PDF — find exercise sections and get their text."""

import re
from collections import Counter
from pathlib import Path

import pymupdf

from extractor.models import Section

# Table-of-contents titles that mark an exercise section.
# Singular words with \b on purpose: "Limits Drill 1" matches, a part title like "Part IV: Drills" does not.
EXERCISE_SECTION_TITLES = re.compile(
    r"review questions|\bpractice test\b|\bpractice exam\b|\bdiagnostic test\b|\bdrill\b|\bquiz\b"
    r"|^exercises?$|^problems?$|ejercicios|problemas",
    re.IGNORECASE,
)

# Titles of answer/solution sections (also used to exclude them from the exercises).
ANSWER_SECTION_TITLES = re.compile(r"solutions?|answers?|explanations?|soluciones|respuestas", re.IGNORECASE)


# Titles that mention a test but are not exercises ("How to Score Practice Test 1").
NOT_EXERCISE_TITLES = re.compile(r"\bhow to\b|\bscor(e|ing)\b|strateg|\bguide\b|\boverview\b", re.IGNORECASE)

# Untitled answer bookmarks that continue the answer section just before them.
GENERIC_ANSWER_TITLES = re.compile(r"^(answer key|answers?|explanations?|solutions?)$", re.IGNORECASE)


def find_exercise_sections(pdf_path: Path, skip_titles: re.Pattern | None = None) -> list[Section]:
    """Sections that contain exercises (e.g. "Chapter 3 Review Questions", "Limits Drill 1").

    If a matching bookmark contains another matching bookmark (e.g. "Part II: Practice Test 1"
    around "Practice Test 1"), only the inner one is kept, so exercises are not counted twice.
    skip_titles: more titles that are not exercises (from the book's format, see formats.py).
    """
    sections = _find_sections(
        pdf_path,
        keep=lambda title: bool(EXERCISE_SECTION_TITLES.search(title))
        and not ANSWER_SECTION_TITLES.search(title)
        and not NOT_EXERCISE_TITLES.search(title)
        and not (skip_titles and skip_titles.search(title)),
    )
    return [
        s for s in sections
        if not any(o is not s and s.start_page <= o.start_page and o.end_page <= s.end_page
                   and (o.start_page, o.end_page) != (s.start_page, s.end_page) for o in sections)
    ]


def find_answer_sections(pdf_path: Path) -> list[Section]:
    """Sections that contain answers (e.g. "Solutions to Chapter Review Questions").

    Untitled bookmarks such as "Answer Key" or "Explanations" that directly follow an answer
    section are merged into it (e.g. "Diagnostic Test Answers and Explanations" + "Explanations").
    """
    merged: list[Section] = []
    for s in _find_sections(pdf_path, keep=lambda title: bool(ANSWER_SECTION_TITLES.search(title))):
        if GENERIC_ANSWER_TITLES.match(s.title) and merged and s.start_page <= merged[-1].end_page + 1:
            merged[-1].end_page = max(merged[-1].end_page, s.end_page)
        else:
            merged.append(s)
    return merged


def _find_sections(pdf_path: Path, keep) -> list[Section]:
    """Use the PDF's table of contents (bookmarks) to locate sections whose title passes `keep`.

    A section runs from its bookmark's page until the page before the next bookmark at the
    same or a higher level, so sub-bookmarks (e.g. "Answer Key", "Explanations") stay inside it.
    """
    with pymupdf.open(pdf_path) as doc:
        toc = doc.get_toc()  # list of [level, title, page]
        page_count = doc.page_count

    sections = []
    for i, (level, title, page) in enumerate(toc):
        if not keep(title.strip()):
            continue
        following = [p for lvl, _t, p in toc[i + 1:] if lvl <= level]
        next_page = following[0] if following else page_count + 1
        end_page = max(page, next_page - 1)
        sections.append(Section(title=title.strip(), start_page=page, end_page=end_page))
    return sections


IMAGE_MARKER = "[[IMG:{}]]"     # placed in the text where an image appears
PARAGRAPH_MARKER = "[[P]]"      # line placed between paragraphs (blocks separated by a vertical gap)
PARAGRAPH_GAP = 6               # pt: a smaller gap between text blocks is the same paragraph (EPUB)
PDF_PARAGRAPH_FACTOR = 1.3      # PDFs: a gap 1.3× the page's usual line gap starts a new paragraph
MIN_IMAGE_SIZE = 60             # points: smaller images (icons, inline formula pieces) are not figures
MAX_IMAGE_COVERAGE = 0.7        # images covering more of the page are scan backgrounds, not figures
IMAGE_DPI = 150


def from_title(pages: list[tuple[int, str]], title: str) -> list[tuple[int, str]]:
    """Drop the text above the section's title on its first page (sections often start mid-page,
    after the end of the previous chapter). If no line on that page is the title, nothing changes."""
    if not pages:
        return pages
    norm = lambda s: re.sub(r"\s+", " ", s).strip().lower()
    wanted = norm(title)
    page_number, text = pages[0]
    lines = text.split("\n")
    for i, line in enumerate(lines):
        if norm(line) == wanted:
            return [(page_number, "\n".join(lines[i:]))] + pages[1:]
    return pages


def read_pages(pdf_path: Path, start_page: int, end_page: int, images: dict[str, bytes] | None = None,
               min_width: float = MIN_IMAGE_SIZE, min_height: float = MIN_IMAGE_SIZE,
               id_prefix: str = "p") -> list[tuple[int, str]]:
    """Return [(page_number, text), ...] for an inclusive, 1-based page range.

    If `images` is a dict, each figure on the pages is rendered as PNG and stored in it under an id
    (e.g. "p27_1"), and a marker line "[[IMG:p27_1]]" is put in the text where the image appears,
    so the parser can attach it to the right exercise.
    """
    with pymupdf.open(pdf_path) as doc:
        if images is None:
            return [(n, doc[n - 1].get_text()) for n in range(start_page, end_page + 1)]
        state: dict = {"min_width": min_width, "min_height": min_height, "prefix": id_prefix}   # shared across pages
        return [(n, _text_with_images(doc[n - 1], n, images, state)) for n in range(start_page, end_page + 1)]


def _text_with_images(page, page_number: int, images: dict[str, bytes], state: dict | None = None) -> str:
    """The page text (same as get_text()), with a marker line where each figure is."""
    state = {} if state is None else state
    page_area = page.rect.width * page.rect.height
    parts, seen, count = [], set(), 0
    previous = state.get("previous")   # (id, width, height, fits) of the last figure, if no text came after it
    flags = pymupdf.TEXTFLAGS_BLOCKS | pymupdf.TEXT_PRESERVE_IMAGES
    blocks = page.get_text("blocks", flags=flags)
    originals = _original_images(page) if any(b[6] == 1 for b in blocks) else {}
    last_bottom = None                 # bottom of the previous block on this page
    paragraph_gap = _paragraph_gap(page, blocks)
    dollars = state.get("dollars", 0)  # "$" seen on earlier pages (a formula can continue on the next page)
    in_formula = lambda: (dollars + "".join(parts).count("$")) % 2 == 1
    for x0, y0, x1, y1, text, _block_no, block_type in blocks:
        # A vertical gap before this block starts a new paragraph (not inside an open $...$ formula).
        if last_bottom is not None and y0 - last_bottom >= paragraph_gap and not in_formula():
            parts.append("\n" + PARAGRAPH_MARKER + "\n")
        last_bottom = y1 if last_bottom is None else max(last_bottom, y1)
        if block_type == 0:
            # Lines indented with non-breaking spaces are separate lines in the book (stacked equations).
            if not in_formula():
                text = re.sub(r"\n(?=\u00a0)", "\n" + PARAGRAPH_MARKER + "\n", text)
            parts.append(text)
            if text.strip():
                previous = None
            continue
        width, height = x1 - x0, y1 - y0
        box = (round(x0), round(y0), round(x1), round(y1))
        if width < state.get("min_width", MIN_IMAGE_SIZE) or height < state.get("min_height", MIN_IMAGE_SIZE) \
                or width * height >= MAX_IMAGE_COVERAGE * page_area or box in seen:
            continue
        seen.add(box)
        clip = pymupdf.Rect(x0, y0, x1, y1)
        png = _image_png(page, clip, originals.get(box))
        r = page.rect
        fits = x0 > r.x0 + 1 and y0 > r.y0 + 1 and x1 < r.x1 - 1 and y1 < r.y1 - 1   # not cut by the page edge
        # Same figure twice in a row at two sizes (EPUBs often have one copy per reading system),
        # possibly across a page break: keep one copy — the larger one, unless it is cut by the page edge.
        # (A copy that reaches the page edge right after another image is also a duplicate: it was squeezed.)
        similar = previous and abs(width / height - previous[1] / previous[2]) < 0.06 * (width / height)
        if previous and (similar or not fits):
            if fits and (width > previous[1] or not previous[3]):
                images[previous[0]] = png
                previous = (previous[0], width, height, fits)
            continue
        count += 1
        image_id = f"{state.get('prefix', 'p')}{page_number}_{count}"
        images[image_id] = png
        small = width < MIN_IMAGE_SIZE or height < MIN_IMAGE_SIZE      # formula-sized, part of a line
        parts.append("\n" + IMAGE_MARKER.format(image_id + (":inline" if small else "")) + "\n")
        previous = (image_id, width, height, fits)
    state["previous"] = previous
    state["dollars"] = dollars + "".join(parts).count("$")
    return "".join(parts)


def _paragraph_gap(page, blocks) -> float:
    """Smallest vertical gap between blocks that means a new paragraph. EPUBs (laid out by PyMuPDF):
    lines of a paragraph touch, paragraphs are spaced. PDFs: each line can be its own block, so
    compare with the page's most common gap between lines."""
    if page.parent.is_reflowable:
        return PARAGRAPH_GAP
    gaps, bottom = [], None
    for block in blocks:
        if bottom is not None and block[1] > bottom:
            gaps.append(round(block[1] - bottom))
        bottom = block[3] if bottom is None else max(bottom, block[3])
    usual = Counter(gaps).most_common(1)[0][0] if gaps else 0
    return max(PARAGRAPH_GAP, PDF_PARAGRAPH_FACTOR * usual)


def _original_images(page) -> dict[tuple, dict]:
    """The image files embedded in the page, by their (rounded) position."""
    flags = pymupdf.TEXTFLAGS_DICT | pymupdf.TEXT_PRESERVE_IMAGES
    return {tuple(round(v) for v in b["bbox"]): b
            for b in page.get_text("dict", flags=flags)["blocks"] if b.get("type") == 1}


def _image_png(page, clip, original: dict | None) -> bytes:
    """The figure as PNG: the original embedded image if possible, otherwise a screenshot of its area.

    The original is better: it has full resolution, and nothing drawn over it (e.g. a text line the
    EPUB layout placed too close) gets in.
    """
    if original and original.get("image") and not original.get("mask"):
        try:
            pix = pymupdf.Pixmap(original["image"])
            if pix.n - pix.alpha >= 4:          # CMYK -> RGB
                pix = pymupdf.Pixmap(pymupdf.csRGB, pix)
            dpi = max(1, round(pix.width * 72 / clip.width))   # records the image's size in the book
            pix.set_dpi(dpi, dpi)
            return pix.tobytes("png")
        except Exception:
            pass                                # unusual format: use the screenshot
    pix = page.get_pixmap(clip=clip, dpi=IMAGE_DPI)
    pix.set_dpi(IMAGE_DPI, IMAGE_DPI)
    return pix.tobytes("png")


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
