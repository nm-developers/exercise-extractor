"""Formulas of digital PDFs: glyph positions -> LaTeX.

In a digital PDF a formula is not text in reading order: a fraction is a numerator, a bar and a
denominator drawn at different heights; "x²" is a small raised "2". get_text() returns these pieces in
a scrambled order ("lim x→2 x x x x −− − + 2 2 2 8 15"). This module rebuilds the formula from where
each glyph is drawn:
- a thin horizontal bar with glyphs above and below it -> \\frac{above}{below};
- a bar that starts at a "√" -> \\sqrt{below};
- smaller glyphs raised / lowered next to a glyph -> ^{...} / _{...};
- smaller glyphs under "lim" -> \\lim_{...};
- stacked bracket pieces (⎛ ⎜ ⎝) -> one "(" (\\left( ... \\right) when tall).

to_latex() returns None when it is not sure (an unknown glyph, a layout it does not understand):
the caller then keeps the formula as an image rather than writing wrong math.
"""

from dataclasses import dataclass, field

# Glyph -> LaTeX. Glyphs not listed (and not plain ASCII letters/digits/punctuation) make to_latex give up.
SYMBOLS = {
    "−": "-", "–": "-", "—": "-", "−": "-", "→": "\\to ", "←": "\\leftarrow ", "∞": "\\infty ",
    "≤": "\\le ", "≥": "\\ge ", "≠": "\\ne ", "≈": "\\approx ", "±": "\\pm ", "×": "\\times ", "·": "\\cdot ",
    "⋅": "\\cdot ", "÷": "\\div ", "π": "\\pi ", "θ": "\\theta ", "α": "\\alpha ", "β": "\\beta ",
    "Δ": "\\Delta ", "∆": "\\Delta ", "δ": "\\delta ", "ε": "\\varepsilon ", "λ": "\\lambda ", "μ": "\\mu ",
    "σ": "\\sigma ", "ω": "\\omega ", "φ": "\\varphi ", "∫": "\\int ", "∑": "\\sum ", "√": "\\sqrt",
    "′": "'", "″": "''", "∪": "\\cup ", "∩": "\\cap ", "∈": "\\in ", "°": "^{\\circ}", "∠": "\\angle ",
    "⇒": "\\Rightarrow ", "↔": "\\leftrightarrow ", "∂": "\\partial ", "|": "|", "…": "\\ldots ",
    "{": "\\{", "}": "\\}", "%": "\\%",
}
# Symbol fonts with the old (Adobe Symbol) encoding show math signs as Latin-1 letters: "¥" is ∞.
SYMBOLS.update({"¥": "\\infty ", "®": "\\to ", "£": "\\le ", "³": "\\ge ", "¹": "\\ne ", "´": "\\times ",
                "¢": "'", "²": "''", "»": "\\approx ", "Þ": "\\Rightarrow ", "Î": "\\in ",
                "Ö": "\\sqrt", "¼": "\\ldots "})
# Symbol fonts with the old encoding (a Latin letter stands for a Greek one / a math sign).
OLD_SYMBOL_FONTS = ("SymbolPS", "SymbolMT", "SymbolStd")
OLD_SYMBOL = {"p": "\\pi ", "q": "\\theta ", "a": "\\alpha ", "b": "\\beta ", "D": "\\Delta ", "d": "\\delta ",
              "l": "\\lambda ", "m": "\\mu ", "s": "\\sigma ", "w": "\\omega ", "f": "\\varphi ", "e": "\\varepsilon "}
# Integral signs some fonts encode as accented letters.
INTEGRAL_GLYPHS = {"ò", "ó", "ô", "õ", "∫", "⌠", "⌡", "", "", ""}
# Bracket pieces that are stacked to draw a tall bracket.
LEFT_PIECES = {"⎛", "⎜", "⎝", "", "", "", "", "", "", "⎡", "⎢", "⎣"}
RIGHT_PIECES = {"⎞", "⎟", "⎠", "", "", "", "", "", "", "⎤", "⎥", "⎦"}
FUNCTIONS = ("arcsin", "arccos", "arctan", "sin", "cos", "tan", "sec", "csc", "cot", "lim", "ln", "log",
             "exp", "max", "min")


@dataclass
class Glyph:
    text: str
    x0: float
    y0: float
    x1: float
    y1: float
    size: float
    base: float                  # baseline (y)
    font: str = ""
    latex: str | None = None     # already converted (a composite: fraction, root, bracket...)

    @property
    def cx(self) -> float:
        return (self.x0 + self.x1) / 2

    @property
    def cy(self) -> float:
        return (self.y0 + self.y1) / 2


@dataclass
class Bar:
    x0: float
    y: float
    x1: float


@dataclass
class _Box:
    """A glyph or a group being built (with its bounding box and baseline)."""
    items: list = field(default_factory=list)


def _glyph_latex(g: Glyph) -> str | None:
    if g.latex is not None:
        return g.latex
    out = []
    # Fonts with a private encoding: only the glyphs known to be right are trusted (else: an image).
    if g.font.startswith("SymbolMT"):
        if any(ch not in "+−=′∪∑π" for ch in g.text if not ch.isspace()):
            return None
    if g.font.startswith("MathematicalPi"):
        primes = {"9": "'", "0": "''"}                   # "9" is a prime (f′), "0" a double prime (f″)
        return "".join(primes[c] for c in g.text.strip()) if set(g.text.strip()) <= set(primes) else None
    old_symbol = g.font.startswith(OLD_SYMBOL_FONTS)
    for ch in g.text:
        if ch.isspace():
            continue
        if ch in INTEGRAL_GLYPHS:
            out.append("\\int ")
        elif old_symbol and ch in OLD_SYMBOL:
            out.append(OLD_SYMBOL[ch])
        elif ch in SYMBOLS:
            out.append(SYMBOLS[ch])
        elif ch.isascii() and (ch.isalnum() or ch in "()[]=+-<>,.;:!'/*"):
            out.append(ch)
        else:
            return None                                   # unknown glyph: not sure
    text = "".join(out)
    for name in FUNCTIONS:                                 # "sin" -> "\sin " (only whole runs of letters)
        if text == name:
            return f"\\{name} "
    return text


def to_latex(glyphs: list[Glyph], bars: list[Bar]) -> str | None:
    """LaTeX of one formula (without $), or None if it can't be rebuilt with confidence."""
    try:
        latex = _build([g for g in glyphs if g.text.strip() or g.latex], list(bars))
    except (_Unsure, ValueError, IndexError, KeyError, RecursionError):
        return None
    if latex is None:
        return None
    latex = " ".join(latex.split())
    return latex.replace("\\to ", "\\to ").strip() or None


class _Unsure(Exception):
    pass


def _build(glyphs: list[Glyph], bars: list[Bar]) -> str:
    if not glyphs:
        return ""
    glyphs = _merge_brackets(glyphs)
    # 1. Roots: a bar starting at the right edge of a "√".
    for bar in sorted(bars, key=lambda b: b.x1 - b.x0, reverse=True):
        root = next((g for g in glyphs if g.text.strip() == "√" and abs(g.x1 - bar.x0) < 3
                     and g.y0 - 2 <= bar.y <= g.y0 + 4), None)
        if root:
            inside = [g for g in glyphs if g is not root and bar.x0 - 1 <= g.cx <= bar.x1 + 1 and g.cy > bar.y]
            inner_bars = [b for b in bars if b is not bar and b.x0 >= bar.x0 - 1 and b.x1 <= bar.x1 + 1 and b.y > bar.y]
            body = _build(inside, inner_bars)
            rest = [g for g in glyphs if g is not root and g not in inside]
            new = Glyph("", root.x0, min(bar.y, root.y0), bar.x1, max([root.y1] + [g.y1 for g in inside]),
                        root.size, root.base, latex=f"\\sqrt{{{body}}}")
            return _build(rest + [new], [b for b in bars if b is not bar and b not in inner_bars])
    # 2. Fractions: the widest bar with glyphs above and below it.
    for bar in sorted(bars, key=lambda b: b.x1 - b.x0, reverse=True):
        within = lambda g: bar.x0 - 1.5 <= g.cx <= bar.x1 + 1.5
        above = [g for g in glyphs if within(g) and g.cy < bar.y]
        below = [g for g in glyphs if within(g) and g.cy > bar.y]
        if not above or not below:
            continue
        # Only the glyphs close to the bar (not a formula on the line above/below).
        above = _stack_near(above, bar.y, upward=True)
        below = _stack_near(below, bar.y, upward=False)
        inner = lambda part, up: [b for b in bars if b is not bar and bar.x0 - 1.5 <= (b.x0 + b.x1) / 2 <= bar.x1 + 1.5
                                  and ((b.y < bar.y) if up else (b.y > bar.y))
                                  and any(g.y0 - 3 <= b.y <= g.y1 + 3 for g in part)]
        bars_above, bars_below = inner(above, True), inner(below, False)
        numerator, denominator = _build(above, bars_above), _build(below, bars_below)
        rest = [g for g in glyphs if g not in above and g not in below]
        size = max(g.size for g in above + below)
        new = Glyph("", bar.x0, min(g.y0 for g in above), bar.x1, max(g.y1 for g in below), size,
                    bar.y + size * 0.3, latex=f"\\frac{{{numerator}}}{{{denominator}}}")
        return _build(rest + [new], [b for b in bars if b is not bar and b not in bars_above + bars_below])
    for bar in bars:
        # A bar right on top of glyphs (an overline, a root drawn as a line...) would be lost: not sure.
        # Other bars (an underline, a table rule) are not part of the formula.
        if any(bar.x0 - 1 <= g.cx <= bar.x1 + 1 and 0 <= g.y0 - bar.y < 2.5 for g in glyphs):
            raise _Unsure("a bar that is neither a fraction nor a root")
    return _row(glyphs)


def _stack_near(part: list[Glyph], y: float, upward: bool) -> list[Glyph]:
    """Glyphs of a numerator (upward) or denominator: keep those connected to the bar, not farther ones."""
    part = sorted(part, key=lambda g: -g.y1 if upward else g.y0)
    edge = y
    kept = []
    for g in part:
        gap = (edge - g.y1) if upward else (g.y0 - edge)
        if gap > max(4.0, g.size * 0.6) and kept:
            break
        kept.append(g)
        edge = min(edge, g.y0) if upward else max(edge, g.y1)
    return kept


def _merge_brackets(glyphs: list[Glyph]) -> list[Glyph]:
    """Stacked bracket pieces at the same x -> one tall "(" or ")"."""
    out, used = [], set()
    for i, g in enumerate(glyphs):
        if i in used:
            continue
        ch = g.text.strip()
        if ch and all(c in LEFT_PIECES | RIGHT_PIECES for c in ch):
            left = ch[0] in LEFT_PIECES
            group = [j for j, h in enumerate(glyphs) if j not in used and h.text.strip()
                     and all(c in (LEFT_PIECES if left else RIGHT_PIECES) for c in h.text.strip())
                     and abs(h.cx - g.cx) < 2.5]
            used.update(group)
            parts = [glyphs[j] for j in group]
            square = any(c in "⎡⎢⎣⎤⎥⎦" for h in parts for c in h.text)
            out.append(Glyph("", min(h.x0 for h in parts), min(h.y0 for h in parts), max(h.x1 for h in parts),
                             max(h.y1 for h in parts), g.size, g.base,
                             latex=("\\left[" if square else "\\left(") if left else ("\\right]" if square else "\\right)")))
        else:
            out.append(g)
    # \left without its \right (or in the wrong order) is invalid LaTeX: use plain brackets then.
    depth, valid = 0, True
    for g in sorted(out, key=lambda g: g.x0):
        if g.latex and g.latex.startswith("\\left"):
            depth += 1
        elif g.latex and g.latex.startswith("\\right"):
            depth -= 1
            valid = valid and depth >= 0
    if depth != 0 or not valid:
        for g in out:
            if g.latex and g.latex.startswith(("\\left", "\\right")):
                g.latex = g.latex[-1]
    return out


def _row(glyphs: list[Glyph]) -> str:
    """Glyphs without bars: the main line, with super/subscripts and limits under "lim"."""
    glyphs = sorted(glyphs, key=lambda g: g.x0)
    main_size = _main_size(glyphs)
    big = [g for g in glyphs if g.size >= main_size * 0.85 or g.latex]
    base = _main_baseline(big or glyphs)
    centers = sorted(g.cy for g in (big or glyphs) if main_size * 0.85 <= g.size <= main_size * 1.2) or [0]
    center = centers[len(centers) // 2]
    # "lim" with its limit written under it: \lim_{x\to 2}.
    under: dict[int, str] = {}
    taken: set[int] = set()
    for i, g in enumerate(glyphs):
        if g.text.strip() == "lim":
            below = [j for j, h in enumerate(glyphs) if j != i and h.size < g.size * 0.85
                     and g.x0 - 3 <= h.cx <= g.x1 + 3 and h.y0 > g.base - 2]
            if below:
                under[i] = _row([glyphs[j] for j in below])
                taken.update(below)
    # Integral signs with their limits next to them (small, above/below the middle): \int_{a}^{b}.
    limits: dict[int, str] = {}
    for i, g in enumerate(glyphs):
        if g.latex is None and g.text.strip() and all(c in INTEGRAL_GLYPHS for c in g.text.strip()):
            side = [j for j, h in enumerate(glyphs) if j not in taken and h.size < main_size * 0.85
                    and g.x0 - 1 <= h.x0 <= g.x1 + 4 and h.latex is None]
            grew = True
            while grew:                                   # "-2", "10": glyphs right after a limit glyph
                grew = False
                for j, h in enumerate(glyphs):
                    if j not in side and j not in taken and h.size < main_size * 0.85 and h.latex is None and any(
                            0 <= h.x0 - glyphs[k].x1 < 1.5 and abs(h.cy - glyphs[k].cy) < 2 for k in side):
                        side.append(j)
                        grew = True
            upper = [glyphs[j] for j in side if glyphs[j].cy < g.cy]
            lower = [glyphs[j] for j in side if glyphs[j].cy >= g.cy]
            if side:
                limits[i] = (f"_{{{_row(lower)}}}" if lower else "") + (f"^{{{_row(upper)}}}" if upper else "")
                taken.update(side)
    out: list[str] = []
    previous: Glyph | None = None
    used = set(taken)
    for i, g in enumerate(glyphs):
        if i in used:
            continue
        if i in under:
            out.append(f"\\lim_{{{under[i]}}}")
            previous = g
            continue
        if i in limits:
            out.append(f"\\int{limits[i]} ")
            previous = g
            continue
        script = g.size < main_size * 0.85 and not g.latex and previous is not None
        if script:
            # A run of script glyphs at the same height: one ^{...} or _{...}.
            group = [i]
            for j in range(i + 1, len(glyphs)):
                h = glyphs[j]
                if h.size < main_size * 0.85 and not h.latex and abs(h.base - g.base) < 1.2 and j not in used:
                    group.append(j)
                else:
                    break
            used.update(group)
            text = "".join(_need(_glyph_latex(glyphs[j])) for j in group)
            under_lim = previous is not None and previous.text.strip() == "lim" and g.y0 > previous.base - 1
            if under_lim:
                out.append(f"_{{{text}}}")
            elif g.base < base - 1.0:
                out.append(f"^{{{text}}}")
            elif g.base > base + 1.0:
                out.append(f"_{{{text}}}")
            else:
                out.append(text)                         # small but on the line: normal text
            continue
        if abs(g.cy - center) > max(2.5, main_size * 0.35) and not g.latex and main_size * 0.85 <= g.size <= main_size * 1.2:
            raise _Unsure("a full-size glyph off the line")
        latex = _need(_glyph_latex(g))
        if out and previous is not None and g.x0 - previous.x1 > main_size * 0.25 and _word(out[-1]) and _word(latex):
            out.append(" ")
        out.append(latex)
        previous = g
    return "".join(out)


def _main_size(glyphs: list[Glyph]) -> float:
    """The size of the formula's main line: the largest glyph, not counting brackets and integral signs
    (often drawn bigger) or parts already built (fractions...)."""
    plain = [g.size for g in glyphs if g.latex is None and g.text.strip()
             and not all(c in "()[]{}|" or c in INTEGRAL_GLYPHS for c in g.text.strip())]
    return max(plain) if plain else max(g.size for g in glyphs)


def _main_baseline(glyphs: list[Glyph]) -> float:
    counts: dict[float, int] = {}
    for g in glyphs:
        key = round(g.base * 2) / 2
        counts[key] = counts.get(key, 0) + len(g.text.strip() or "x")
    return max(counts, key=counts.get)


def _word(latex: str) -> bool:
    return bool(latex) and (latex[-1].isalnum() or latex[0].isalnum())


def _need(latex: str | None) -> str:
    if latex is None:
        raise _Unsure("unknown glyph")
    return latex
