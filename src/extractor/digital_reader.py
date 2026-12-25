"""Reader for digital PDFs laid out like the digital AP exam ("TPR-digital" format).

Each question is a card: its number in a black box, "Mark for Review", the question, and the options
in rounded boxes with circled letters Ⓐ Ⓑ Ⓒ Ⓓ, often in two columns. The PDF's own text layer has all
of it (numbers, letters, words), but in drawing order, and formulas as scattered glyphs.

read_pages() rebuilds each page as the plain text the parser already understands:
    12. Evaluate $\\lim_{x\\to 2}\\frac{x^{2}-x-2}{x^{2}-8x+15}$.
    (A) $0$
    (B) $\\frac{2}{3}$
    ...
- page headers and footers (Univers font) and "Mark for Review" are dropped;
- the card number becomes "12." and a circled letter "(A)";
- two-column pages are read left column first;
- formulas are rebuilt as LaTeX from the glyph positions (pdf_math.py); a formula it can't rebuild
  with confidence is kept as a small image;
- graphs and other drawings become figure images (as in pdf_reader).
"""

import re
from dataclasses import dataclass, field
from pathlib import Path

import pymupdf

from extractor.pdf_math import INTEGRAL_GLYPHS, LEFT_PIECES, RIGHT_PIECES, Bar, Glyph, to_latex

BRACKET_PIECES = LEFT_PIECES | RIGHT_PIECES
from extractor.pdf_reader import IMAGE_MARKER

IMAGE_ID = re.compile(r"\[\[IMG:([^:\]]+)")
HEADER_FONTS = re.compile(r"^Univers", re.IGNORECASE)              # running headers, page numbers (and headings)
NUMBER_FONT = re.compile(r"NotoSans-Bold", re.IGNORECASE)          # card numbers
LETTER_FONT = re.compile(r"NotoSans-Medium", re.IGNORECASE)        # circled option letters
MARK = "Mark for Review"
MATH_FONTS = re.compile(r"^(Times-|TimesLT-|Euclid|Symbol|MathematicalPi|TimesNewRomanPS|MT-?Extra|Mathematica)",
                        re.IGNORECASE)
ITALIC_TEXT = re.compile(r"Italic", re.IGNORECASE)
OPERATOR_ONLY = re.compile(r"^(?:[()\[\]=+\-–−<>≤≥,.:;0-9′'|]+|lim|sin|cos|tan|sec|csc|cot|ln|log|arcsin|arccos|arctan|dx|dy|dt)$")
IMAGE_DPI = 200
SYMBOL_CODES = re.compile(r"SymbolMT|MathematicalPi")   # fonts whose letters and digits stand for symbols
FIGURE_MIN = 40                # points: a drawing cluster smaller than this is not a figure


@dataclass
class _Token:
    text: str
    x0: float
    y0: float
    x1: float
    y1: float
    size: float
    base: float
    font: str
    kind: str = "text"          # text, math, number, letter
    figure: bool = False        # inside a figure (drawn in its image)

    @property
    def cx(self) -> float:
        return (self.x0 + self.x1) / 2

    @property
    def cy(self) -> float:
        return (self.y0 + self.y1) / 2

    def glyph(self) -> Glyph:
        return Glyph(self.text, self.x0, self.y0, self.x1, self.y1, self.size, self.base, self.font)


@dataclass
class _Item:
    """One piece of a line: text, a formula, a figure, a card number or an option letter."""
    text: str
    x0: float
    y0: float
    x1: float
    y1: float
    kind: str = "text"
    size: float = 10
    crop: object = None        # a formula image: the page area in its picture, when wider than x0..y1

    @property
    def cy(self) -> float:
        return (self.y0 + self.y1) / 2


@dataclass
class _Line:
    items: list = field(default_factory=list)
    y0: float = 0
    y1: float = 0


def read_pages(pdf_path: Path, start_page: int, end_page: int, images: dict[str, bytes],
               id_prefix: str = "p", formulas: set[str] | None = None,
               formula_characters: dict[str, str] | None = None) -> list[tuple[int, str]]:
    """[(page_number, text), ...] for an inclusive, 1-based page range (same shape as pdf_reader).
    formulas: gets the ids of the formula images (formulas not rebuilt with confidence), for math OCR.
    formula_characters: gets the printed characters inside each of them ({id: characters}), to check that OCR."""
    with pymupdf.open(pdf_path) as doc:
        return [(n, page_text(doc[n - 1], n, images, id_prefix, formulas, formula_characters)) for n in range(start_page, end_page + 1)]


def page_text(page, page_number: int, images: dict[str, bytes], id_prefix: str = "p",
              formulas: set[str] | None = None, formula_characters: dict[str, str] | None = None) -> str:
    tokens = _tokens(page)
    bars, figures, option_boxes, others = _drawings(page, tokens)
    _mark_fraction_parts(tokens, bars)
    count = [0]

    def new_image(rect, inline: bool) -> str:
        count[0] += 1
        image_id = f"{id_prefix}{page_number}_{count[0]}"
        pix = page.get_pixmap(clip=rect, dpi=IMAGE_DPI)
        pix.set_dpi(IMAGE_DPI, IMAGE_DPI)
        images[image_id] = pix.tobytes("png")
        if inline and formulas is not None:
            formulas.add(image_id)
        if inline and formula_characters is not None:
            # (not from the symbol fonts: there "1" is a plus sign, "3" an arrow or a multiplication sign...)
            formula_characters[image_id] = " ".join(t.text for t in tokens if t.kind in ("text", "math")
                                                    and rect.contains(pymupdf.Point(t.cx, t.cy))
                                                    and not SYMBOL_CODES.match(t.font))
        return IMAGE_MARKER.format(image_id + (":inline" if inline else ""))

    items: list[_Item] = []
    for rect in figures:
        for t in tokens:
            if rect.contains(pymupdf.Point(t.cx, t.cy)) and t.kind in ("text", "math"):
                t.figure = True
        items.append(_Item(new_image(rect, False), rect.x0, rect.y0, rect.x1, rect.y1, "figure"))
    live = [t for t in tokens if not t.figure]
    zones = _math_zones(live, bars)
    areas = [pymupdf.Rect(min(t.x0 for t in z) - 1, min([t.y0 for t in z] + [b.y - 1 for b in zb]) - 1,
                          max(t.x1 for t in z) + 1, max([t.y1 for t in z] + [b.y + 1 for b in zb]) + 1)
             for z, zb in zones]
    for zone, zone_bars in zones:
        glyphs = [t.glyph() for t in zone]
        x0, y0 = min(t.x0 for t in zone), min([t.y0 for t in zone] + [b.y - 1 for b in zone_bars])
        x1, y1 = max(t.x1 for t in zone), max([t.y1 for t in zone] + [b.y + 1 for b in zone_bars])
        # A line or shape drawn inside the formula that is not a fraction bar (a root sign drawn as a path,
        # a tall bracket...) would be lost in the rebuilt LaTeX: then the formula goes to math OCR.
        area = pymupdf.Rect(x0 - 1, y0 - 1, x1 + 1, y1 + 1)
        size = max(t.size for t in zone)
        drawn = [r for r in others if area.intersects(r)]
        latex = None if drawn else to_latex(glyphs, zone_bars)
        if latex is not None:
            items.append(_Item(f"${latex}$", x0, y0, x1, y1, "math", size))
        else:
            # The image for math OCR includes the small drawings of the formula that stick out of its glyphs
            # (an integral sign drawn as a path, left of its limits; a root sign...), else they are cut off.
            # Not a drawing shared with another formula (a brace around two lines): it would bring part of
            # the other formula into the image. (Sharing it with an integral's limits is fine.)
            rect = pymupdf.Rect(area)
            for r in drawn:
                sticks_out = max(area.x0 - r.x0, r.x1 - area.x1, area.y0 - r.y0, r.y1 - area.y1) > 1.5
                shared = any(other != area and other.intersects(r) and other.width > 2 * size for other in areas)
                if sticks_out and not shared and r.width <= 3 * size and r.height <= 3 * size:
                    rect |= r
            items.append(_Item(new_image(rect, True), x0, y0, x1, y1, "image", size,
                               crop=rect if rect != area else None))
        for t in zone:
            t.figure = True
    for t in live:
        if not t.figure:
            items.append(_Item(t.text, t.x0, t.y0, t.x1, t.y1, t.kind, t.size))
    items = _whole_formulas(items, option_boxes, new_image, images, formulas)
    items = _options(items, option_boxes, page)
    lines = [line for line in _reading_order(items, page) if not _running_header(line)]
    return _emit(lines)


# ---------------------------------------------------------------- tokens

def _tokens(page) -> list[_Token]:
    """Words and glyph runs with position, size, baseline and font (headers, "Mark for Review" dropped)."""
    out: list[_Token] = []
    # TEXT_CLIP: these books also draw hidden (clipped) copies of their formulas, at another size.
    raw = page.get_text("rawdict", flags=pymupdf.TEXT_PRESERVE_WHITESPACE | pymupdf.TEXT_CLIP)
    for block in raw["blocks"]:
        for line in block.get("lines", []):
            for span in line["spans"]:
                font, size = span["font"], span["size"]
                top, bottom = span["bbox"][1], span["bbox"][3]
                if HEADER_FONTS.match(font) and (bottom < 90 or top > page.rect.height - 100):
                    continue                             # running header / footer (headings in the page stay)
                current: list = []

                def flush():
                    text = "".join(c["c"] for c in current)
                    if text.strip():
                        xs0 = [c["bbox"][0] for c in current if c["c"].strip()]
                        xs1 = [c["bbox"][2] for c in current if c["c"].strip()]
                        out.append(_Token(text.strip(), min(xs0), span["bbox"][1], max(xs1), span["bbox"][3],
                                          size, span["origin"][1], font))
                    current.clear()

                for c in span["chars"]:
                    piece = c["c"] in BRACKET_PIECES
                    if current and (piece or current[-1]["c"] in BRACKET_PIECES):
                        flush()                          # a bracket piece is a glyph of its own
                    if c["c"].isspace() or (current and c["bbox"][0] - current[-1]["bbox"][2] > size * 0.25):
                        flush()
                        if c["c"].isspace():
                            continue
                    current.append(c)
                flush()
    # "Mark for Review" (a few words) and the card numbers next to it.
    marks = [t for t in out if t.font.startswith("NotoSans-Regular")]
    out = [t for t in out if t not in marks]
    for t in out:
        if NUMBER_FONT.search(t.font) and t.text.isdigit():
            t.kind = "number"
        elif LETTER_FONT.search(t.font) and len(t.text) == 1 and t.text in "ABCDE":
            t.kind = "letter"
        elif MATH_FONTS.match(t.font):
            t.kind = "math"
        elif ITALIC_TEXT.search(t.font) and len(t.text) <= 2 and t.text.isalpha():
            t.kind = "math"                              # an italic variable in the text: x, f, dx
        elif t.text == "lim":
            t.kind = "math"
    _mark_scripts(out)
    _mark_operators(out)
    return [t for t in out if t.text not in ("\x07",)]


def _mark_scripts(tokens: list[_Token]) -> None:
    """Small raised/lowered glyphs right after a math glyph (x² written with a text font) are math too."""
    for _ in range(2):
        math = [t for t in tokens if t.kind == "math"]
        for t in tokens:
            if t.kind != "text" or len(t.text) > 4 or not OPERATOR_ONLY.match(t.text):
                continue
            for m in math:
                smaller = t.size < m.size * 0.9 or t.size < 8
                beside = -1 <= t.x0 - m.x1 < 3 and abs(t.base - m.base) > 1 and t.y0 < m.y1 + 2 and t.y1 > m.y0 - 2
                limit = m.x0 - 3 < t.cx < m.x1 + 6 and (0 <= t.y0 - m.y1 < 4 or 0 <= m.y0 - t.y1 < 4)
                if smaller and (beside or limit):
                    t.kind = "math"
                    break


def _mark_fraction_parts(tokens: list[_Token], bars: list[Bar]) -> None:
    """Digits in a text font just above/below a fraction bar that belongs to a formula are math too."""
    near_bar = lambda t, b: b.x0 - 1.5 <= t.cx <= b.x1 + 1.5 and (0 <= b.y - t.y1 < 4 or 0 <= t.y0 - b.y < 4)
    for bar in bars:
        parts = [t for t in tokens if near_bar(t, bar)]
        above = [t for t in parts if t.cy < bar.y]
        below = [t for t in parts if t.cy > bar.y]
        plain_fraction = above and below and all(OPERATOR_ONLY.match(t.text) for t in parts)
        if plain_fraction or any(t.kind == "math" for t in parts):
            for t in tokens:
                if t.kind == "text" and OPERATOR_ONLY.match(t.text) and near_bar(t, bar):
                    t.kind = "math"
    _mark_operators(tokens)


def _mark_operators(tokens: list[_Token]) -> None:
    """Digits, brackets and signs in a text font, written between math glyphs ("f(x) = 3"), are math."""
    for _ in range(2):
        math = [t for t in tokens if t.kind == "math"]
        for t in tokens:
            if t.kind != "text" or not OPERATOR_ONLY.match(t.text):
                continue
            gap = max(4.0, t.size * 0.6)
            near = lambda m: abs(m.base - t.base) < 2.5 and (-0.5 <= t.x0 - m.x1 < gap or -0.5 <= m.x0 - t.x1 < gap)
            if any(near(m) for m in math):
                t.kind = "math"


# ---------------------------------------------------------------- drawings: fraction bars and figures

def _drawings(page, tokens: list[_Token]) -> tuple[list[Bar], list, list, list]:
    """(thin horizontal bars that may belong to formulas, figure rectangles, option boxes,
    the other small drawings — they may be part of a formula, e.g. a root sign)."""
    page_rect = page.rect
    bars, shapes, boxes = [], [], []
    keep_out = [t for t in tokens if t.kind in ("number", "letter")]
    for d, r in _visible_drawings(page):
        if r.height < 1.6 and 2 <= r.width <= 200:
            # One drawing can hold several bars (both fraction bars of "dy/dx = 1/(x-1)²").
            pieces = []
            for item in d.get("items", []):
                if item[0] == "l" and abs(item[1].y - item[2].y) < 0.6:
                    pieces.append((min(item[1].x, item[2].x), max(item[1].x, item[2].x)))
                elif item[0] == "re" and item[1].height < 1.6:
                    pieces.append((item[1].x0, item[1].x1))
            for x0, x1 in pieces or [(r.x0, r.x1)]:
                x0, x1 = max(x0, r.x0), min(x1, r.x1)               # (the visible part)
                if x1 - x0 >= 2:
                    bars.append(Bar(x0, (r.y0 + r.y1) / 2, x1))
            continue
        if r.width > page_rect.width * 0.8 or r.height > page_rect.height * 0.6:
            continue                                     # page frames, side tabs
        if r.height < 1.6 or (r.width < 3 and r.height < 3):
            continue                                     # long rules, dots
        # Boxes around a card number / an option letter / the "Mark for Review" bar are decoration.
        # (The whole number inside: an integral sign drawn as a path only touches its limits.)
        inside = [t for t in keep_out if r.x0 - 1 <= t.x0 and t.x1 <= r.x1 + 1 and r.y0 - 1 <= t.y0 and t.y1 <= r.y1 + 1]
        if inside:
            if len(inside) == 1 and inside[0].kind == "letter" and r.width > 60:
                boxes.append(pymupdf.Rect(r))           # an option's box: its content is that option
            continue
        if d.get("fill") and not d.get("items", [])[1:] and r.width > 60 and r.height < 30:
            continue                                     # a plain filled band (e.g. the grey review bar)
        shapes.append(pymupdf.Rect(r.x0 - 0.5, r.y0 - 0.5, r.x1 + 0.5, r.y1 + 0.5))   # (a line has no width)
    # Figures: clusters of the remaining drawings.
    clusters: list = []
    for r in sorted(shapes, key=lambda r: (r.y0, r.x0)):
        grown = pymupdf.Rect(r.x0 - 8, r.y0 - 8, r.x1 + 8, r.y1 + 8)
        hit = [c for c in clusters if c.intersects(grown)]
        merged = pymupdf.Rect(r)
        for c in hit:
            merged |= c
            clusters.remove(c)
        clusters.append(merged)
    figures = []
    for c in clusters:
        if c.width < FIGURE_MIN or c.height < FIGURE_MIN:
            continue
        # Labels around a graph (axis numbers, "x", "y") belong to the figure; the short words of a
        # sentence just above or below it ("the", "is") don't.
        top, bottom = c.y0, c.y1
        for t in tokens:
            if t.kind in ("math", "text") and len(t.text) <= 4 and c.x0 - 14 <= t.cx <= c.x1 + 14 \
                    and c.y0 - 12 <= t.cy <= c.y1 + 12 \
                    and (top <= t.cy <= bottom or not _in_sentence(t, tokens)):
                c |= pymupdf.Rect(t.x0, t.y0, t.x1, t.y1)
        figures.append(pymupdf.Rect(c.x0 - 2, c.y0 - 2, c.x1 + 2, c.y1 + 2))
    # Bars inside a figure are part of its drawing.
    bars = [b for b in bars if not any(f.contains(pymupdf.Point((b.x0 + b.x1) / 2, b.y)) for f in figures)]
    # One box per option (the drawing may be drawn twice: fill and outline).
    unique = []
    for b in sorted(boxes, key=lambda b: b.width * b.height):
        if not any(abs(b.x0 - u.x0) < 2 and abs(b.y0 - u.y0) < 2 for u in unique):
            unique.append(b)
    others = [s for s in shapes if not any(f.intersects(s) for f in figures)]
    return bars, figures, unique, others


def _in_sentence(token: _Token, tokens: list[_Token]) -> bool:
    """Is it on a line of prose (three or more words of 4+ letters)?"""
    words = [t for t in tokens if t.kind == "text" and abs(t.cy - token.cy) < 4
             and len(t.text) >= 4 and t.text.strip(".,:;()").isalpha()]
    return len(words) >= 3


def _visible_drawings(page):
    """(drawing, its visible rectangle) for each drawing not hidden by a clipping path."""
    scissors: dict[int, object] = {}
    for d in page.get_drawings(extended=True):
        level = d.get("level", 0)
        if d["type"] == "clip":
            scissors = {k: v for k, v in scissors.items() if k < level}
            if d.get("scissor") is not None:
                scissors[level] = pymupdf.Rect(d["scissor"])
            continue
        if d["type"] == "group" or "rect" not in d:
            continue
        r = pymupdf.Rect(d["rect"])
        for k, clip in scissors.items():
            if k < level:
                if r.height < 0.5:                       # a line: clip only its length
                    r = pymupdf.Rect(max(r.x0, clip.x0), r.y0, min(r.x1, clip.x1), r.y1)
                    if r.x1 <= r.x0 or not (clip.y0 - 0.5 <= r.y0 <= clip.y1 + 0.5):
                        r = None
                        break
                elif r.width < 0.5:                      # a vertical line (a graph's y-axis): clip only its height
                    r = pymupdf.Rect(r.x0, max(r.y0, clip.y0), r.x1, min(r.y1, clip.y1))
                    if r.y1 <= r.y0 or not (clip.x0 - 0.5 <= r.x0 <= clip.x1 + 0.5):
                        r = None
                        break
                else:
                    r = r & clip
                    if r.is_empty:
                        r = None
                        break
        if r is not None:
            yield d, r


# ---------------------------------------------------------------- formulas

def _math_zones(tokens: list[_Token], bars: list[Bar]) -> list[tuple[list[_Token], list[Bar]]]:
    """Groups of math glyphs that form one formula, with their fraction/root bars."""
    math = [t for t in tokens if t.kind == "math"]
    parent = list(range(len(math)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    def join(i, j):
        parent[find(i)] = find(j)

    for i, a in enumerate(math):
        for j in range(i + 1, len(math)):
            b = math[j]
            gap_x = max(a.x0, b.x0) - min(a.x1, b.x1)
            overlap_y = min(a.y1, b.y1) - max(a.y0, b.y0)
            small = min(a.size, b.size) < max(a.size, b.size) * 0.85
            integral = any(c in INTEGRAL_GLYPHS for c in a.text + b.text)
            reach = max(a.size, b.size) * (0.9 if integral else 0.45)
            if gap_x < reach and overlap_y > min(a.y1 - a.y0, b.y1 - b.y0) * 0.3:
                join(i, j)                               # side by side on the same line (or a script)
            elif small and gap_x < 2 and overlap_y > -3:
                join(i, j)                               # a script slightly above/below
            elif small and (a.text == "lim" or b.text == "lim") and overlap_y > -4 and \
                    min(a.x1, b.x1) - max(a.x0, b.x0) > -2:
                join(i, j)                               # the limit under "lim"
    # Bars: tie the glyphs just above and just below each bar (fraction or root).
    bar_of: dict[int, list[Bar]] = {}
    for bar in bars:
        touching = [i for i, t in enumerate(math) if bar.x0 - 1.5 <= t.cx <= bar.x1 + 1.5
                    and (0 <= bar.y - t.y1 < 4 or 0 <= t.y0 - bar.y < 4 or t.y0 - 1 <= bar.y <= t.y1 + 1)]
        root = [i for i, t in enumerate(math) if t.text == "√" and abs(t.x1 - bar.x0) < 3]
        touching += root
        if len(touching) < 2:
            continue
        for k in touching[1:]:
            join(touching[0], k)
        bar_of.setdefault(touching[0], []).append(bar)
    groups: dict[int, list[int]] = {}
    for i in range(len(math)):
        groups.setdefault(find(i), []).append(i)
    zones = []
    for root, members in groups.items():
        zone_bars = [b for i, bs in bar_of.items() if find(i) == root for b in bs]
        zones.append(([math[i] for i in members], zone_bars))
    return zones


def _whole_formulas(items: list[_Item], boxes: list, new_image, images: dict, formulas: set | None) -> list[_Item]:
    """A formula that goes to math OCR is sent whole: pieces of it (split by brackets or root signs drawn
    as lines) and everything between them become one image. In an option box, the whole option."""
    def drop(item):
        image_id = IMAGE_ID.search(item.text)
        if image_id:
            images.pop(image_id.group(1), None)
            if formulas is not None:
                formulas.discard(image_id.group(1))

    def replace(group, rect, grow=True):
        for item in group:
            if item.kind == "image":
                drop(item)
        crop = pymupdf.Rect(rect)
        for item in group:
            if grow and item.crop is not None:           # (keeps an integral or root sign drawn beside it)
                crop |= item.crop
        return [i for i in items if i not in group] + [
            _Item(new_image(crop, True), rect.x0, rect.y0, rect.x1, rect.y1, "image", max(i.size for i in group),
                  crop=crop if crop != rect else None)]

    # 1. Options with a formula to read: the whole option (without its letter).
    for box in boxes:
        inside = [i for i in items if box.contains(pymupdf.Point((i.x0 + i.x1) / 2, i.cy))]
        if not any(i.kind == "image" for i in inside) or any(i.kind == "figure" for i in inside):
            continue
        letter = next((i for i in inside if i.kind == "letter"), None)
        content = [i for i in inside if i is not letter]
        left = ((letter.x0 + letter.x1) / 2 + 10) if letter else box.x0 + 4         # past the letter's circle
        rect = pymupdf.Rect(left, box.y0 + 2, box.x1 - 4, box.y1 - 2)    # inside the box's border
        items = replace(content, rect, grow=False)      # (the box already holds the whole option)
    # 2. Elsewhere: formula images on the same line, close together, with what is between them.
    while True:
        formula = [i for i in items if i.kind == "image"]
        pair = next(((a, b) for a in formula for b in formula if a is not b and a.x1 <= b.x0 < a.x1 + 25
                     and min(a.y1, b.y1) - max(a.y0, b.y0) > 0.4 * min(a.y1 - a.y0, b.y1 - b.y0)), None)
        if not pair:
            break
        a, b = pair
        rect = pymupdf.Rect(a.x0, min(a.y0, b.y0), b.x1, max(a.y1, b.y1))
        between = [i for i in items if i.kind in ("text", "math", "image") and rect.contains(pymupdf.Point((i.x0 + i.x1) / 2, i.cy))]
        items = replace(list({id(i): i for i in [a, b] + between}.values()), rect)
    return items


def _options(items: list[_Item], boxes: list, page) -> list[_Item]:
    """Everything inside an option box becomes one item "(A) ..." (so options laid out in a grid, with a
    graph under each letter, keep their own content)."""
    for box in sorted(boxes, key=lambda b: (b.y0, b.x0)):
        inside = [i for i in items if box.contains(pymupdf.Point((i.x0 + i.x1) / 2, i.cy)) and i.kind != "option"]
        letters = [i for i in inside if i.kind == "letter"]
        if len(letters) != 1:
            continue
        rest = [i for i in inside if i is not letters[0]]
        body = _emit(_reading_order(rest, page)) if rest else ""
        first, _, more = body.partition("\n")
        if first.startswith("[[IMG:") or not first:
            text = f"({letters[0].text})" + ("\n" + body if body else "")
        else:
            text = f"({letters[0].text}) {first}" + ("\n" + more if more else "")
        items = [i for i in items if i not in inside]
        items.append(_Item(text, box.x0, box.y0, box.x1, box.y1, "option"))
    return items


# ---------------------------------------------------------------- reading order and text

def _reading_order(items: list[_Item], page) -> list[_Line]:
    numbers = sorted({round(i.x0) for i in items if i.kind == "number"})
    split = None
    if numbers and numbers[-1] - numbers[0] > 150:          # two columns of cards
        split = numbers[-1] - 8
    if split is None:
        columns = [items]
    else:
        # Above the first card (titles, instructions): one column across the page. Then left, then right.
        top = min(i.y0 for i in items if i.kind == "number") - 2
        columns = [[i for i in items if i.y1 <= top],
                   [i for i in items if i.y1 > top and (i.x0 + i.x1) / 2 < split],
                   [i for i in items if i.y1 > top and (i.x0 + i.x1) / 2 >= split]]
    lines: list[_Line] = []
    for column in columns:
        column_lines: list[_Line] = []
        for item in sorted(column, key=lambda i: (i.cy, i.x0)):
            target = None
            for line in column_lines:
                if item.kind in ("figure", "option"):
                    break
                if line.y0 - 2 <= item.cy <= line.y1 + 2 or item.y0 <= (line.y0 + line.y1) / 2 <= item.y1:
                    if not any(i.kind in ("figure", "option") for i in line.items):
                        target = line
            if target is None:
                target = _Line([], item.y0, item.y1)
                column_lines.append(target)
            target.items.append(item)
            if item.kind not in ("math", "image") or len(target.items) == 1:
                target.y0, target.y1 = min(target.y0, item.y0), max(target.y1, item.y1)
        lines += sorted(column_lines, key=lambda line: line.y0)
    return lines


RUNNING_HEADER = re.compile(r"^section\s+[ivx]+$", re.IGNORECASE)    # the "Section I" tab at the top of a page


def _running_header(line: _Line) -> bool:
    text = " ".join(i.text for i in sorted(line.items, key=lambda i: i.x0))
    return line.y1 < 80 and bool(RUNNING_HEADER.match(text))


def _emit(lines: list[_Line]) -> str:
    out: list[str] = []
    pending = ""                                          # "12." waiting for the question's first line
    for line in lines:
        parts, previous = [], None
        for item in sorted(line.items, key=lambda i: i.x0):
            if item.kind == "number":
                if parts:
                    out.append(" ".join(parts))
                    parts = []
                pending = f"{item.text}."
                previous = None
                continue
            if item.kind == "letter" and not parts:
                parts.append(f"({item.text})")
                previous = item
                continue
            if item.kind in ("figure", "option") or (item.kind == "image" and not parts):
                if parts:
                    out.append(" ".join(parts))
                    parts = []
                if pending:
                    out.append(pending)
                    pending = ""
                out.append(item.text)
                previous = None
                continue
            if item.kind == "image":                      # a formula image inside a sentence: its own line
                out.append(" ".join(parts))
                out.append(item.text)
                parts = []
                previous = None
                continue
            glue = previous is not None and item.x0 - previous.x1 < item.size * 0.12
            if previous is not None and item.kind == "math" and previous.kind == "math" and parts \
                    and item.x0 - previous.x1 < item.size * 0.6:
                parts[-1] = parts[-1][:-1] + " " + item.text[1:]      # two formulas side by side: one
            elif glue and parts and not (item.text.startswith("$") or parts[-1].endswith("$")):
                parts[-1] += item.text
            elif glue and parts and item.text[:1] in ".,;:)":
                parts[-1] += item.text
            else:
                parts.append(item.text)
            previous = item
        if parts:
            text = " ".join(parts)
            if pending:
                text = f"{pending} {text}"
                pending = ""
            out.append(text)
    if pending:
        out.append(pending)
    return "\n".join(out)
