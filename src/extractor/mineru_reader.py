"""Optional reader for PDFs (--pdf-mineru: scanned PDFs; --pdf-mineru-all: all PDFs): read the exercise pages with MinerU.

MinerU (https://github.com/opendatalab/MinerU) runs locally and turns page images into Markdown,
with formulas as LaTeX ($...$) and figures as embedded images. Only the pages of the exercise and
answer sections are read, never the whole book. The book file is never modified.

The Markdown of each page is saved in "<book folder>/.mineru_cache/<book>.json", so MinerU reads
each page only once; later runs reuse it. The cache remembers the tier (quality level) of each page:
a page read at a lower tier than the one asked for is read again; one read at the same or a higher
tier is reused.

Then the Markdown is turned into the same kind of text pdf_reader gives the parser:
one line per line of the book, "[[P]]" between paragraphs and "[[IMG:id]]" where a figure is.

Requires:  pip install -e ".[mineru]"   (the models are downloaded the first time)
"""

import base64
import json
import re
import time
from html.parser import HTMLParser
from pathlib import Path

import pymupdf

from extractor.formulas import normalize_latex
from extractor.pdf_reader import IMAGE_MARKER, MIN_IMAGE_SIZE, PARAGRAPH_MARKER

CACHE_FOLDER = ".mineru_cache"
TIERS = ("flash", "basic", "standard", "advanced")   # MinerU quality tiers, lowest to highest
DEFAULT_TIER = "standard"  # "advanced" needs a graphics card (GPU)
IMAGE_DPI = 200            # MinerU crops figures from pages rendered at 200 dpi

# ![...](data:image/jpeg;base64,....) — a figure embedded in the Markdown
EMBEDDED_IMAGE = re.compile(r"!\[[^\]]*\]\(data:image/[\w+]+;base64,([A-Za-z0-9+/=\s]+)\)")
OTHER_IMAGE = re.compile(r"!\[[^\]]*\]\([^)]*\)")                  # a link to an image file: not kept
DISPLAY_MATH = re.compile(r"\$\$(.+?)\$\$", re.DOTALL)
# MinerU's "image analysis" adds its own description of a figure after it (a guessed table of a graph,
# the words it read in a drawing) in a <details> block. It is not in the book (and often wrong): removed.
IMAGE_ANALYSIS = re.compile(r"<details>.*?</details>", re.DOTALL | re.IGNORECASE)
TEXT_GROUP = re.compile(r"(\\text\s*\{[^{}]*\})")             # \text{At } in a formula: spaces kept
HTML_TABLE = re.compile(r"<table.*?</table>", re.DOTALL | re.IGNORECASE)
HEADING = re.compile(r"^#{1,6}\s+")
INLINE_MATH = re.compile(r"(\$[^$]+\$)")
MARKDOWN_ESCAPE = re.compile(r"\\([-*_#+.!()\[\]`>|~])")           # "\-" -> "-", "\*" -> "*"
OPTION = re.compile(r"(?:^|\s)\(([A-E])\)\s")                       # "(A) " inside a line


class MineruBook:
    """The MinerU Markdown of a book's pages, read once and cached."""

    def __init__(self, pdf_path: Path, tier: str = DEFAULT_TIER, parse_mode: str = "ocr"):
        if tier not in TIERS:
            raise ValueError(f"Unknown MinerU tier '{tier}'. Choose one of: {', '.join(TIERS)}")
        self.pdf_path = pdf_path
        self.tier = tier
        self.parse_mode = parse_mode           # set by the book's format (formats.py)
        self.cache_file = pdf_path.parent / CACHE_FOLDER / f"{pdf_path.stem}.json"
        self.pages: dict[int, str] = {}
        self.tiers: dict[int, str] = {}        # tier each page was read at
        if self.cache_file.is_file():
            data = json.loads(self.cache_file.read_text(encoding="utf-8"))
            self.pages = {int(n): md for n, md in data.get("pages", {}).items()}
            # Older caches have one tier for the whole file.
            page_tiers = data.get("page_tiers", {})
            self.tiers = {n: page_tiers.get(str(n), data.get("tier", DEFAULT_TIER)) for n in self.pages}
        self._parser = None

    def _has(self, n: int) -> bool:
        """Is page n cached at the asked tier or a higher one?"""
        return n in self.pages and TIERS.index(self.tiers.get(n, DEFAULT_TIER)) >= TIERS.index(self.tier)

    def load(self, ranges: list[tuple[int, int]]) -> None:
        """Make sure every page in these (start, end) ranges has been read. MinerU reads the missing
        pages range by range, and the cache is saved after each one (a stopped run loses little)."""
        todo = []
        for start, end in sorted(set(ranges)):
            missing = [n for n in range(start, end + 1) if not self._has(n) and not any(n in t for t in todo)]
            if missing:
                todo.append(missing)
        total = sum(len(t) for t in todo)
        if not total:
            print(f"   📄 MinerU: all pages already read (cache: {self.cache_file.name})")
            return
        print(f"   📄 MinerU ({self.tier}): reading {total} pages (the first time can take a long while)...")
        done = 0
        for numbers in todo:
            began = time.time()
            self.pages.update(self._read(numbers))
            self.tiers.update({n: self.tier for n in numbers})
            self._save()
            done += len(numbers)
            seconds = time.time() - began
            print(f"      pages {numbers[0]}–{numbers[-1]}: {seconds:.0f} s "
                  f"({seconds / len(numbers):.1f} s/page) — {done}/{total} done")

    def read_pages(self, start_page: int, end_page: int, images: dict[str, bytes],
                   id_prefix: str = "p") -> list[tuple[int, str]]:
        """Same result as pdf_reader.read_pages: [(page_number, text), ...] with paragraph and image markers."""
        return [(n, markdown_to_text(self.pages.get(n, ""), n, images, id_prefix))
                for n in range(start_page, end_page + 1)]

    def _read(self, numbers: list[int]) -> dict[int, str]:
        """Run MinerU on these pages (1-based) and return the Markdown of each one."""
        if self._parser is None:
            try:
                from mineru.parser import MinerUParser
            except ImportError:
                raise RuntimeError('MinerU is not installed. Run: pip install -e ".[mineru]"') from None
            # parse_mode (from the book format): "ocr" reads the page images (a scanned book's own text layer
            # is often poor); "txt" takes the words from the PDF's text layer.
            # Local only: the remote service (which would upload the book) is never used.
            # image_analysis=False: no made-up descriptions of figures (see IMAGE_ANALYSIS).
            self._parser = MinerUParser(tier=self.tier, parse_mode=self.parse_mode, image_analysis=False)
        page_range = ",".join(f"{a}-{b}" if a != b else f"{a}" for a, b in _runs(numbers))
        result = self._parser.parse(self.pdf_path, page_range=page_range)
        return _markdown_by_page(result, numbers)

    def _save(self) -> None:
        self.cache_file.parent.mkdir(parents=True, exist_ok=True)
        numbers = sorted(self.pages)
        data = {"page_tiers": {str(n): self.tiers.get(n, self.tier) for n in numbers},
                "pages": {str(n): self.pages[n] for n in numbers}}
        temp = self.cache_file.with_suffix(".tmp")
        temp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        temp.replace(self.cache_file)


FORMULA_CACHE_VERSION = 2  # 2: one formula per MinerU call
FORMULA_SCALE = 2.5        # formula images are enlarged on their page (MinerU reads small text badly)


def formulas_to_latex(crops: dict[str, bytes], cache_file: Path, tier: str = DEFAULT_TIER) -> dict[str, str]:
    """Math OCR with MinerU for formula images: {image id: text with $...$}. Each image becomes a small
    one-page PDF that MinerU reads on its own, and the results are cached by image content in
    `cache_file`, so later runs (even without MinerU, e.g. on a laptop) reuse them. An image MinerU reads
    as a figure, or as nothing, is left out (it stays an image)."""
    import hashlib
    import tempfile
    cache: dict[str, str] = {}
    if cache_file.is_file():
        saved = json.loads(cache_file.read_text(encoding="utf-8"))
        if saved.get("version") == FORMULA_CACHE_VERSION:   # older caches (formulas read together) are not trusted
            cache = saved.get("formulas", {})
    key = {image_id: hashlib.sha1(png).hexdigest() for image_id, png in crops.items()}
    todo = [image_id for image_id in crops if key[image_id] not in cache]
    if todo:
        try:
            from mineru.parser import MinerUParser
        except ImportError:
            print(f"   ⚠ {len(todo)} formulas kept as images: MinerU is not installed here "
                  "(run once where it is, e.g. RunPod; the results are cached)")
            todo = []
    if todo:
        print(f"   🧮 MinerU ({tier}): reading {len(todo)} formulas...")
        began = time.time()
        parser = MinerUParser(tier=tier, parse_mode="ocr", image_analysis=False)
        # One small PDF per formula, read on its own: read together, MinerU may join or drop pages
        # (a formula's text then lands on another one's page).
        with tempfile.TemporaryDirectory() as folder:
            for k, image_id in enumerate(todo, 1):
                pdf_path = Path(folder) / f"formula{k}.pdf"
                pix = pymupdf.Pixmap(crops[image_id])
                width = pix.width * 72 / IMAGE_DPI * FORMULA_SCALE
                height = pix.height * 72 / IMAGE_DPI * FORMULA_SCALE
                with pymupdf.open() as doc:
                    page = doc.new_page(width=width + 40, height=height + 40)
                    page.insert_image(pymupdf.Rect(20, 20, 20 + width, 20 + height), stream=crops[image_id])
                    doc.save(pdf_path)
                try:
                    cache[key[image_id]] = parser.parse(pdf_path).markdown()
                except Exception as error:                   # one bad formula: it stays an image
                    print(f"      formula {image_id}: {error}")
                    cache[key[image_id]] = ""
                if k % 25 == 0 or k == len(todo):
                    print(f"      {k}/{len(todo)} formulas")
                    _save_formulas(cache_file, cache)              # a stopped run loses little
        print(f"      {time.time() - began:.0f} s")
    out = {}
    for image_id in crops:
        text = _formula_text(cache.get(key[image_id], ""))
        if text:
            out[image_id] = text
    return out


def _save_formulas(cache_file: Path, cache: dict[str, str]) -> None:
    cache_file.parent.mkdir(parents=True, exist_ok=True)
    data = {"version": FORMULA_CACHE_VERSION, "formulas": cache}
    cache_file.write_text(json.dumps(data, ensure_ascii=False, indent=0), encoding="utf-8")


def _formula_text(markdown: str) -> str | None:
    """MinerU's Markdown of one formula image -> one line with $...$, or None (empty, or read as a figure)."""
    markdown = IMAGE_ANALYSIS.sub("", markdown or "")
    if not markdown.strip() or EMBEDDED_IMAGE.search(markdown) or OTHER_IMAGE.search(markdown) or "<table" in markdown:
        return None
    text = DISPLAY_MATH.sub(lambda m: f"${_normalize(m.group(1).strip())}$", markdown)
    text = INLINE_MATH.sub(lambda m: f"${_normalize(m.group(0)[1:-1].strip())}$", text)
    text = HEADING.sub("", " ".join(line.strip() for line in text.splitlines() if line.strip()))
    return _unescape(" ".join(text.split())) or None


def _runs(numbers: list[int]) -> list[tuple[int, int]]:
    """[23, 24, 25, 30] -> [(23, 25), (30, 30)]"""
    runs: list[list[int]] = []
    for n in sorted(numbers):
        if runs and n == runs[-1][1] + 1:
            runs[-1][1] = n
        else:
            runs.append([n, n])
    return [(a, b) for a, b in runs]


def _markdown_by_page(result, numbers: list[int]) -> dict[int, str]:
    """Split MinerU's result into one Markdown text per page."""
    from mineru.parser import ParseResult
    pages = list(result.pages)
    if all(p.page_idx + 1 in numbers for p in pages):
        page_numbers = [p.page_idx + 1 for p in pages]       # MinerU kept the book's page numbers
    else:
        page_numbers = numbers[:len(pages)]                   # pages counted from the first one read
    out = {n: "" for n in numbers}
    try:
        for n, page in zip(page_numbers, pages):
            single = result.middle_json.model_copy(update={"pages": [page], "is_full_document": False})
            out[n] = ParseResult(middle_json=single).markdown()
    except Exception:
        out[numbers[0]] = result.markdown()                   # fallback: everything on the first page
    return out


# --- Markdown -> text for the parser ------------------------------------------------

def markdown_to_text(markdown: str, page_number: int, images: dict[str, bytes], id_prefix: str = "p") -> str:
    """Turn MinerU's Markdown of one page into parser lines (see the module docstring)."""
    count = 0

    def image(m: re.Match) -> str:
        nonlocal count
        png, small = _png(m.group(1))
        if png is None:
            return ""
        count += 1
        image_id = f"{id_prefix}{page_number}_{count}"
        images[image_id] = png
        return "\n\n" + IMAGE_MARKER.format(image_id + (":inline" if small else "")) + "\n\n"

    text = IMAGE_ANALYSIS.sub("", markdown)          # (also in pages cached before image_analysis=False)
    text = EMBEDDED_IMAGE.sub(image, text)
    text = OTHER_IMAGE.sub("", text)
    text = HTML_TABLE.sub(lambda m: "\n\n" + _html_table(m.group(0)) + "\n\n", text)
    text = DISPLAY_MATH.sub(lambda m: "\n\n$\\displaystyle " + _normalize(m.group(1)) + "$\n\n", text)

    lines: list[str] = []
    for raw in text.split("\n"):
        line = HEADING.sub("", raw.strip())
        if not line:
            if lines and lines[-1] != PARAGRAPH_MARKER:
                lines.append(PARAGRAPH_MARKER)
            continue
        line = _unescape(line)
        if line.startswith("|"):
            # Table rows: one paragraph each, so they stay on separate lines.
            if lines and lines[-1] != PARAGRAPH_MARKER:
                lines.append(PARAGRAPH_MARKER)
            lines += [line, PARAGRAPH_MARKER]
            continue
        lines += _split_options(line)
    while lines and lines[-1] == PARAGRAPH_MARKER:
        lines.pop()
    return "\n".join(lines) + "\n"


def _normalize(latex: str) -> str:
    """normalize_latex (drops MinerU's spaces between tokens), but the words inside \\text{...} keep their
    spaces: "\\text{At } x = 0" stays readable ("At x = 0", not "Atx=0")."""
    parts = TEXT_GROUP.split(latex)
    return "".join(p if i % 2 else normalize_latex(p) for i, p in enumerate(parts))


def _png(data: str) -> tuple[bytes | None, bool]:
    """Base64 image -> (PNG with its size in the book recorded as dpi, is it formula-sized?)."""
    try:
        pix = pymupdf.Pixmap(base64.b64decode(re.sub(r"\s", "", data)))
        if pix.n - pix.alpha >= 4:          # CMYK -> RGB
            pix = pymupdf.Pixmap(pymupdf.csRGB, pix)
        pix.set_dpi(IMAGE_DPI, IMAGE_DPI)
        width, height = pix.width * 72 / IMAGE_DPI, pix.height * 72 / IMAGE_DPI   # in points
        return pix.tobytes("png"), width < MIN_IMAGE_SIZE or height < MIN_IMAGE_SIZE
    except Exception:
        return None, False


def _unescape(line: str) -> str:
    """Markdown escapes ("\\-", "\\*") back to plain characters, outside $...$ formulas."""
    parts = INLINE_MATH.split(line)
    return "".join(p if i % 2 else MARKDOWN_ESCAPE.sub(r"\1", p) for i, p in enumerate(parts))


def _split_options(line: str) -> list[str]:
    """"4. Evaluate ... (A) x (B) y (C) z" -> one line for the question and one per option.
    Only when the options appear in order (A), (B)... (at least A and B), outside formulas."""
    outside = INLINE_MATH.sub(lambda m: " " * len(m.group(0)), line)   # same positions, formulas blanked
    cuts, expected = [], "A"
    for m in OPTION.finditer(outside):
        if m.group(1) == expected:
            cuts.append(m.start(1) - 1)                                 # position of "("
            expected = chr(ord(expected) + 1)
    if len(cuts) < 2:
        return [line]
    pieces = [line[:cuts[0]]] + [line[a:b] for a, b in zip(cuts, cuts[1:] + [len(line)])]
    return [p.strip() for p in pieces if p.strip()]


class _TableReader(HTMLParser):
    """Rows of cells from an HTML <table> (colspan cells repeated as empty cells)."""

    def __init__(self):
        super().__init__()
        self.rows: list[list[str]] = []
        self._cell: list[str] | None = None
        self._span = 1

    def handle_starttag(self, tag, attrs):
        if tag == "tr":
            self.rows.append([])
        elif tag in ("td", "th"):
            self._cell, self._span = [], int(dict(attrs).get("colspan") or 1)

    def handle_endtag(self, tag):
        if tag in ("td", "th") and self._cell is not None:
            if not self.rows:
                self.rows.append([])
            self.rows[-1] += [" ".join("".join(self._cell).split())] + [""] * (self._span - 1)
            self._cell = None

    def handle_data(self, data):
        if self._cell is not None:
            self._cell.append(data)


def _html_table(html: str) -> str:
    """An HTML table as Markdown table rows ("| a | b |"), one row per line."""
    reader = _TableReader()
    reader.feed(html)
    rows = [r for r in reader.rows if r]
    if not rows:
        return ""
    width = max(len(r) for r in rows)
    rows = [r + [""] * (width - len(r)) for r in rows]
    cell = lambda c: c.replace("|", "\\|")
    lines = ["| " + " | ".join(cell(c) for c in rows[0]) + " |", "|" + " --- |" * width]
    lines += ["| " + " | ".join(cell(c) for c in r) + " |" for r in rows[1:]]
    return "\n".join(lines)
