"""Optional formula step (--epub-formulas): turn inline formula images in EPUBs into text.

Many EPUBs store small formulas (fractions, exponents...) as images, so their text is missing.
For each inline formula image, the replacement text comes from, in order:
  1. the image's alt text, if it has one (books whose format has spoken_formulas, e.g. Barron's 2026+:
     the alt text is the formula read aloud, "start fraction numerator ...", translated to LaTeX by
     spoken_math.py; an alt text that can't be translated, or one like "Images", is not used; for these
     books a formula on its own line, not marked inline, is converted too when its alt text translates);
  2. its file name, if it describes the formula (e.g. "..._40by3_r1.jpg" -> "40/3");
  3. math OCR with Pix2Text-MFR (image -> LaTeX, e.g. "$\\frac{40}{3}$").
Images that are not inline formulas (figures, graphs) are left alone.

The original EPUB is never modified: a temporary copy with the images replaced is extracted
and then deleted. OCR results are cached per book in
"<book folder>/.formula_cache/<book>.pix2text.json", so the slow OCR runs only once per image.
(The older "<book>.json" cache holds pix2tex results and is no longer used.)

Math OCR requires:  pip install -e ".[formulas]"  (installs optimum[onnxruntime]; the
Pix2Text-MFR model downloads automatically the first time).
"""

import html
import io
import json
import re
import tempfile
import zipfile
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from extractor import spoken_math

CACHE_FOLDER = ".formula_cache"
CACHE_SUFFIX = ".pix2text.json"      # one cache per OCR model: results of another model don't mix
OCR_MODEL = "breezedeus/pix2text-mfr"

IMG_TAG = re.compile(r"<img\b[^>]*>", re.IGNORECASE)
ATTR = re.compile(r'(\w[\w-]*)\s*=\s*"([^"]*)"')

# Hints that an image is a small inline formula rather than a figure.
INLINE_CLASS_HINT = re.compile(r"frac|squeeze|inline|math|equat|formula", re.IGNORECASE)
FIGURE_CLASS_HINT = re.compile(r"fig|graph|chart|diagram|cover|logo|photo", re.IGNORECASE)

# Formula described by a file-name token: "40by3", "-1by2", "cosxbysiny".
# Square roots in file names: "root2" = √2, "root2x" = √(2x), "root13by2" = √(13/2), "4byroot3" = 4/√3.
NAME_ROOT = re.compile(r"^root([0-9]*[a-z]?)(?:by([0-9]*[a-z]?))?$", re.IGNORECASE)
NAME_OVER_ROOT = re.compile(r"^([0-9]*[a-z]?)byroot([0-9]*[a-z]?)$", re.IGNORECASE)
NAME_FRACTION = re.compile(r"^(-?[a-z0-9.]{1,10})by(-?[a-z0-9.]{1,10})$", re.IGNORECASE)
MATH_WORDS = re.compile(r"sin|cos|tan|sec|csc|cot|ln|log|pi|theta|sqrt|\d", re.IGNORECASE)
GREEK = re.compile(r"theta|alpha|beta|gamma|delta|lambda|sigma|omega|phi|pi")   # in file names: "piby4"

MAX_OCR_HEIGHT = 160   # pixels: taller images are treated as figures, not inline formulas
MAX_OCR_WIDTH = 5000   # practically no limit: formulas can be long lines (height decides)

# Tiny images (e.g. a 17x54 px "4/3") are often misread by math OCR, and a wrong value is worse
# than a missing one. For them, a result is accepted only if it looks like a simple formula.
TINY_HEIGHT = 60
SIMPLE_PART = r"(?:-?\s*(?:\d+(?:\.\d+)?|[a-z]|\\(?:sin|cos|tan|sec|csc|cot|ln|log|pi|theta|sqrt\{[0-9a-z]+\}))\s*)+"
SIMPLE_FORMULA = re.compile(rf"^(?:\\frac\{{{SIMPLE_PART}\}}\{{{SIMPLE_PART}\}}|{SIMPLE_PART})$")

# Commands that math OCR produces when it misreads an image; they don't appear in AP math/physics.
SUSPICIOUS = re.compile(
    r"\\(?:phantom|vphantom|hphantom|mathcal|cal|not|frown|smile|slash|Upsilon|wp|aleph|natural|flat|sharp"
    r"|clubsuit|spadesuit|heartsuit|diamondsuit|dagger|ddagger|mho|daleth|beth|gimel|mathbb|mathfrak|lceil|rceil|lfloor|rfloor|circ|bigcap|bigcup|prod|coprod|lambda)(?![a-zA-Z])"
)

EMPTY_ACCENT = re.compile(r"\\(?:widehat|hat|tilde|widetilde|bar|overline|underline|vec|dot|ddot|check"
                          r"|breve|acute|grave|overrightarrow)\s*\{\s*\}")    # an accent over nothing
LINE_BREAK = re.compile(r"\\\\(?![a-zA-Z])")   # "\\": a formula within a line of text has none
# Commands starting with "d": OCR often writes a bare "\d" ("\d x", "\dA"), which isn't a command.
D_COMMAND = re.compile(r"\\(d[a-zA-Z]*)")
KNOWN_D_COMMANDS = {"delta", "displaystyle", "div", "dot", "ddot", "dfrac", "det", "dim", "deg", "downarrow",
                    "dots", "dotsc", "dotsb", "dotsm", "ddots", "dagger", "ddagger", "dag", "diamond", "doteq",
                    "dashv", "dbinom", "digamma", "dotplus", "dashrightarrow", "dashleftarrow"}
ASTERISK = re.compile(r"(?<!operatorname)\*")   # "^{*}", "e^{*}": a misread limit or x (not \operatorname*)
BOLD = re.compile(r"\\(?:mathbf|boldsymbol|bf|textbf|pmb)(?![a-zA-Z])")   # AP formulas use no bold
REAL_PART = re.compile(r"\\(?:Re|real|reals|Im|image)(?![a-zA-Z])")   # ℜ, ℑ: not used in AP math
FONT_SIZE = re.compile(r"\\(?:tiny|scriptsize|footnotesize|small|normalsize|large|Large|LARGE|huge|Huge)"
                       r"(?![a-zA-Z])")                                # a real formula has no size commands
QUOTE_PRIME = re.compile(r"'\s*\^\s*\{?\s*\\prime")              # "x^{'^{\prime}}": a misread exponent n
BLANK_RUN = re.compile(r"(?:\s*(?:\\quad|\\qquad|\\;)){6,}")   # 6+ spaces in a row: OCR read nothing


@dataclass
class FormulaStats:
    images: int = 0          # inline formula images found
    from_alt: int = 0
    from_spoken: int = 0     # of from_alt: spoken descriptions translated to LaTeX
    from_name: int = 0
    from_ocr: int = 0
    cached: int = 0          # of the above, how many came from the cache
    failed: int = 0          # left as image (OCR unavailable or failed)
    rejected: int = 0        # OCR result looked wrong: left as image

    def summary(self) -> str:
        spoken = f" ({self.from_spoken} spoken descriptions turned into LaTeX)" if self.from_spoken else ""
        return (f"{self.images} formula images: {self.from_alt} from alt text{spoken}, {self.from_name} from file names, "
                f"{self.from_ocr} by OCR ({self.cached} cached), "
                f"{self.failed} left as image ({self.rejected} of them because the OCR result looked wrong)")


@contextmanager
def epub_with_formulas(epub_path: Path, use_ocr: bool = True, spoken_alt: bool = False):
    """Yield (temporary EPUB path, stats). The temporary file is deleted afterwards.
    spoken_alt: the alt texts are spoken formulas (see the module's docstring; from the book's format)."""
    cache_file = epub_path.parent / CACHE_FOLDER / f"{epub_path.stem}{CACHE_SUFFIX}"
    cache = json.loads(cache_file.read_text(encoding="utf-8")) if cache_file.is_file() else {}
    stats = FormulaStats()
    ocr = _MathOCR() if use_ocr else None

    with tempfile.TemporaryDirectory() as tmp, zipfile.ZipFile(epub_path) as source:
        temp_epub = Path(tmp) / epub_path.name
        with zipfile.ZipFile(temp_epub, "w") as target:
            for info in source.infolist():
                data = source.read(info.filename)
                if info.filename.lower().endswith((".xhtml", ".html", ".htm")):
                    text = data.decode("utf-8", errors="ignore")
                    folder = info.filename.rsplit("/", 1)[0] if "/" in info.filename else ""
                    text = _replace_scripts(text)
                    text = _replace_images(text, folder, source, cache, stats, ocr, spoken_alt)
                    data = text.encode("utf-8")
                # Write with a NEW ZipInfo: writestr() modifies the ZipInfo it gets, and reusing the
                # source's would corrupt later reads from the source (e.g. images for OCR).
                # "mimetype" must stay uncompressed (EPUB rule), so each entry keeps its compression.
                new_info = zipfile.ZipInfo(info.filename, date_time=info.date_time)
                new_info.compress_type = info.compress_type
                new_info.external_attr = info.external_attr
                target.writestr(new_info, data)

        cache_file.parent.mkdir(parents=True, exist_ok=True)
        cache_file.write_text(json.dumps(cache, ensure_ascii=False, indent=1), encoding="utf-8")
        yield temp_epub, stats


def _replace_images(page: str, folder: str, epub: zipfile.ZipFile, cache: dict, stats: FormulaStats, ocr,
                    spoken_alt: bool = False) -> str:
    out, last_end, previous = [], 0, None   # previous = (src, end) of the last replaced image
    for match in IMG_TAG.finditer(page):
        attrs = dict(ATTR.findall(match.group(0)))
        src = attrs.get("src", "")
        if not src or not (_looks_inline(page, match.start(), attrs)
                           or (spoken_alt and _display_formula(attrs))):
            continue
        out.append(page[last_end:match.start()])
        last_end = match.end()

        # Many EPUBs repeat the same image twice in a row (one per reading system): keep one.
        between = page[previous[1]:match.start()] if previous else ""
        if previous and previous[0] == src and len(re.sub(r"<[^>]+>|\s", "", between)) == 0:
            continue
        previous = (src, match.end())

        stats.images += 1
        text = _formula_text(src, attrs, folder, epub, cache, stats, ocr, spoken_alt)
        if text is None:
            stats.failed += 1
            out.append(match.group(0))             # keep the image
            continue
        if _inside_tag(page, match.start(), "sup"):          # exponent: 5x + "4/3" -> 5x$^{\frac{4}{3}}$
            text = f"$^{{{_exponent_latex(text)}}}$"
        else:
            text = f" {text} "
        out.append(html.escape(text))
    out.append(page[last_end:])
    page = "".join(out)
    # "<sup>−<span>$^{\frac{1}{3}}$": text before the image is part of the exponent -> "$^{−\frac{1}{3}}$"
    page = re.sub(r"(<sup\b[^>]*>)([^<$]+)((?:<(?!/?sup\b)[^>]+>)*)\$\^\{",
                  lambda m: f"{m.group(1)}{m.group(3)}$^{{{_script_latex(html.unescape(m.group(2)))}"
                  if m.group(2).strip() else m.group(0), page)
    # "5<em>x</em> <sup>$^{...}$</sup>": no gap before an exponent
    return re.sub(r"\s+(?=(?:<sup\b[^>]*>\s*)+\$\^\{)", "", page)


def _exponent_latex(text: str) -> str:
    """The LaTeX inside an exponent: "4/3" -> "\\frac{4}{3}", "$\\frac{1}{3}$" -> "\\frac{1}{3}"."""
    text = text.strip()
    if text.startswith("$") and text.endswith("$"):
        return text.strip("$").strip()
    m = re.fullmatch(r"(-?[\w.]+)/(-?[\w.]+)", text)
    return f"\\frac{{{m.group(1)}}}{{{m.group(2)}}}" if m else text


# Text superscripts/subscripts, possibly nested: "5<sup>3</sup><sup>x</sup>", "e<sup>−</sup><sup>t<sup>2</sup></sup>".
SCRIPT_TAG = re.compile(r"<(/?)(sup|sub)\b[^>]*>", re.I)
SCRIPT_FUNCTIONS = re.compile(r"\b(sin|cos|tan|sec|csc|cot|ln|log)\b")


def _script_spans(fragment: str):
    """Top-level <sup>/<sub> elements of the fragment: (start, end, kind, inner HTML)."""
    depth, start, kind = 0, 0, ""
    for m in SCRIPT_TAG.finditer(fragment):
        if not m.group(1):                         # opening tag
            if depth == 0:
                start, kind, inner_start = m.start(), m.group(2).lower(), m.end()
            depth += 1
        elif depth:                                # closing tag
            depth -= 1
            if depth == 0:
                yield start, m.end(), kind, fragment[inner_start:m.start()]


def _inner_latex(inner: str) -> str | None:
    """LaTeX for a script's content, nested scripts included ("t<sup>2</sup>" -> "t^{2}").
    None if it contains an image or a link (left alone)."""
    if re.search(r"<(?:img|a)\b", inner, re.I):
        return None
    parts, pos = [], 0
    for start, end, kind, nested in _script_spans(inner):
        body = _inner_latex(nested)
        if body is None:
            return None
        parts += [_script_latex(_plain(inner[pos:start])), ("^{" if kind == "sup" else "_{") + body + "}"]
        pos = end
    parts.append(_script_latex(_plain(inner[pos:])))
    return "".join(parts)


def _plain(fragment: str) -> str:
    return html.unescape(re.sub(r"<[^>]+>", "", fragment))


def _replace_scripts(page: str) -> str:
    """Text superscripts/subscripts -> LaTeX, joining adjacent ones: "5<sup>3</sup><sup>x</sup>" -> "5$^{3x}$".
    (PyMuPDF keeps only the characters, so 5³ˣ would otherwise become "53x".)"""
    out, last_end, run = [], 0, None        # run = [kind, bodies, start, end] of adjacent tags
    def flush():
        if run:
            out.append(page[last_end:run[2]].rstrip(" \t\n"))   # "a <sup>f(x)</sup>": no gap before it
            body = "".join(run[1])
            out.append(html.escape(f"$^{{{body}}}$" if run[0] == "sup" else f"$_{{{body}}}$") if body else "")
    for start, end, kind, inner in _script_spans(page):
        body = _inner_latex(inner)
        if body is None:                    # image or link inside: leave this one alone
            continue
        if run and run[0] == kind and not page[run[3]:start].strip():
            run[1].append(("\\," if page[run[3]:start] else "") + body)
            run[3] = end
            continue
        flush()
        if run:
            last_end = run[3]
        run = [kind, [body], start, end]
    flush()
    if run:
        last_end = run[3]
    out.append(page[last_end:])
    return "".join(out)


def _script_latex(text: str) -> str:
    text = re.sub(r"([\\{}$%#&_^])", r"\\\1", text.strip())
    text = SCRIPT_FUNCTIONS.sub(lambda m: f"\\{m.group(1)} ", text)
    return re.sub(r"\s+", "\\,", text.strip())


def _formula_text(src, attrs, folder, epub, cache, stats, ocr, spoken_alt: bool = False) -> str | None:
    alt = html.unescape(attrs.get("alt", "")).strip() if spoken_alt else attrs.get("alt", "").strip()
    if alt and spoken_alt:
        latex = spoken_math.to_latex(alt) if spoken_math.is_spoken(alt) else None
        if latex:
            stats.from_alt += 1
            stats.from_spoken += 1
            return f"${latex}$"
        alt = ""                       # can't be translated with confidence ("Images"...): file name / OCR
    if alt:
        stats.from_alt += 1
        return alt
    name_text = _from_file_name(src)
    if name_text:
        stats.from_name += 1
        return name_text
    image_bytes = _read_image(epub, folder, src)
    if src in cache:
        latex, from_cache = normalize_latex(cache[src].strip().strip("$")), True
    else:
        if ocr is None or not ocr.available or image_bytes is None:
            return None
        latex, from_cache = ocr.read(image_bytes, MAX_OCR_WIDTH, MAX_OCR_HEIGHT), False
        if not latex:
            return None
        cache[src] = f"${latex}$"          # cache every result: the check below can change without re-running OCR
    # Every OCR result (new or cached) must pass the plausibility check, otherwise the image stays.
    if not plausible_latex(latex, tiny=_is_tiny(image_bytes)):
        stats.rejected += 1
        return None
    stats.from_ocr += 1
    stats.cached += from_cache
    return f"${latex}$"


def plausible_latex(latex: str, tiny: bool = False) -> bool:
    """Does an OCR result look like a real formula? (wrong text is worse than missing text)"""
    if tiny:                                       # tiny images: only simple formulas are trusted
        return bool(SIMPLE_FORMULA.match(latex.replace("\\,", " ")))
    if (SUSPICIOUS.search(latex) or BLANK_RUN.search(latex) or EMPTY_ACCENT.search(latex)
            or LINE_BREAK.search(latex) or ASTERISK.search(latex) or BOLD.search(latex)
            or REAL_PART.search(latex) or FONT_SIZE.search(latex) or QUOTE_PRIME.search(latex)
            or any(c not in KNOWN_D_COMMANDS for c in D_COMMAND.findall(latex))):
        return False
    if latex.count("{") != latex.count("}"):
        return False
    if len(re.findall(r"\\left(?![a-zA-Z])", latex)) != len(re.findall(r"\\right(?![a-zA-Z])", latex)):
        return False
    if latex.count("\\langle") != latex.count("\\rangle"):
        return False
    if "\\displaystyle" in latex[1:] and not latex.lstrip().startswith(("\\displaystyle", "{\\displaystyle")):
        return False                               # \displaystyle in the middle of a formula: OCR noise
    return True


def _is_tiny(image_bytes: bytes | None) -> bool:
    if image_bytes is None:
        return False
    try:
        from PIL import Image
        return Image.open(io.BytesIO(image_bytes)).height <= TINY_HEIGHT
    except Exception:
        return False


def _from_file_name(src: str) -> str | None:
    """'images/Prin_..._epub3_40by3_r1.jpg' -> '40/3'; with a Greek letter or a root, LaTeX:
    'piby4' -> '$\\frac{\\pi}{4}$', 'root13by2' -> '$\\sqrt{\\frac{13}{2}}$'."""
    stem = src.rsplit("/", 1)[-1].rsplit(".", 1)[0]
    for token in reversed(stem.split("_")):
        if (m := NAME_ROOT.match(token)) and m.group(1):
            inside = f"\\frac{{{m.group(1)}}}{{{m.group(2)}}}" if m.group(2) else m.group(1)
            return f"$\\sqrt{{{inside}}}$"
        if (m := NAME_OVER_ROOT.match(token)) and m.group(1) and m.group(2):
            return f"$\\frac{{{m.group(1)}}}{{\\sqrt{{{m.group(2)}}}}}$"
        m = NAME_FRACTION.match(token)
        if m and MATH_WORDS.search(token):
            top, bottom = m.group(1), m.group(2)
            if GREEK.search(token):
                bottom = re.sub(r"(?<=\d)a$", "", bottom)          # "piby6a": "a" marks a second copy
                greek = lambda part: GREEK.sub(lambda g: f"\\{g.group(0)} ", part).replace(" }", "}").strip()
                return f"$\\frac{{{greek(top)}}}{{{greek(bottom)}}}$"
            return f"{top}/{bottom}"
    return None


def _looks_inline(page: str, pos: int, attrs: dict) -> bool:
    css = attrs.get("class", "")
    if FIGURE_CLASS_HINT.search(css):
        return False
    height = attrs.get("height", "")
    if INLINE_CLASS_HINT.search(css) or (height.isdigit() and int(height) <= 60):
        return True
    return _inside_tag(page, pos, "sup") or _inside_tag(page, pos, "sub") or _inside_tag(page, pos, "td")


def _display_formula(attrs: dict) -> bool:
    """A formula on its own line (not marked inline) whose alt text is a spoken formula that translates
    completely ("spoken_alt" books). Figures (alt "Images", "The graph of...") never translate."""
    css = attrs.get("class", "")
    if FIGURE_CLASS_HINT.search(css):       # (a width class, "w-25", is fine: figures have the alt "Images")
        return False
    alt = html.unescape(attrs.get("alt", "")).strip()
    return bool(alt) and spoken_math.is_spoken(alt) and spoken_math.to_latex(alt) is not None


def _inside_tag(page: str, pos: int, tag: str) -> bool:
    """True if `pos` is inside an open <tag> (simple look-back, good enough for inline markup)."""
    before = page[max(0, pos - 2000):pos].lower()
    return before.rfind(f"<{tag}") > before.rfind(f"</{tag}>")


def _read_image(epub: zipfile.ZipFile, folder: str, src: str) -> bytes | None:
    path = src if not folder else f"{folder}/{src}"
    parts = []
    for part in path.split("/"):                 # resolve "../"
        if part == "..":
            if parts: parts.pop()
        elif part not in ("", "."):
            parts.append(part)
    try:
        return epub.read("/".join(parts))
    except KeyError:
        return None


class _MathOCR:
    """Lazy wrapper around Pix2Text-MFR; `available` is False if it can't be loaded."""

    def __init__(self):
        self._model = None
        self._processor = None
        self.available = True
        self._warned = False

    def read(self, image_bytes: bytes, max_width: int, max_height: int) -> str | None:
        if self._model is None and not self._load():
            return None
        from PIL import Image
        image = Image.open(io.BytesIO(image_bytes))
        if image.width > max_width or image.height > max_height:
            return None                            # too big: a figure, not an inline formula
        try:
            pixel_values = self._processor(images=[on_square(image)], return_tensors="pt").pixel_values
            ids = self._model.generate(pixel_values, max_new_tokens=256)
            return normalize_latex(self._processor.batch_decode(ids, skip_special_tokens=True)[0]) or None
        except Exception:
            return None

    def _load(self) -> bool:
        try:
            from transformers import TrOCRProcessor
            from optimum.onnxruntime import ORTModelForVision2Seq
            self._processor = TrOCRProcessor.from_pretrained(OCR_MODEL)
            self._model = ORTModelForVision2Seq.from_pretrained(OCR_MODEL, use_cache=False)
            return True
        except ImportError:
            message = 'Pix2Text-MFR needs optimum. Run: pip install -e ".[formulas]"'
        except Exception as error:                 # e.g. the model could not be downloaded
            message = f"could not load Pix2Text-MFR ({type(error).__name__}: {error})"
        if not self._warned:
            print(f"   ⚠ Formula OCR skipped: {message}")
            self._warned = True
        self.available = False
        return False


def on_square(image, margin: float = 0.1):
    """The formula centred on a white square, proportions unchanged. (The model resizes every image
    to a square: a wide formula would otherwise be stretched and its symbols distorted.)"""
    from PIL import Image
    if image.mode in ("RGBA", "LA", "P"):            # transparent background -> white
        image = Image.alpha_composite(Image.new("RGBA", image.size, "white"), image.convert("RGBA"))
    image = image.convert("RGB")
    side = int(max(image.size) * (1 + 2 * margin))
    canvas = Image.new("RGB", (side, side), "white")
    canvas.paste(image, ((side - image.width) // 2, (side - image.height) // 2))
    return canvas


def normalize_latex(latex: str) -> str:
    """Pix2Text-MFR puts a space between all tokens ("\\frac { 1 6 } { x }", "\\operatorname { s i n }").
    Drop them, except where needed: between a command and a following letter ("\\cos x"), and in "\\ "."""
    out = ""
    for token in latex.split():
        if out and ((re.search(r"\\[a-zA-Z]+$", out) and re.match(r"[a-zA-Z]", token))
                    or re.search(r"(?<!\\)\\$", out)):     # "\\ " (a space command) stays
            out += " "
        out += token
    return out
