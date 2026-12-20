"""Spoken formula descriptions -> LaTeX (Barron's EPUBs, 2026 edition onwards).

These books store each formula as an image whose alt text is the formula read aloud for screen
readers, e.g.

    "limit x approaches to infinity of start fraction numerator 3 x squared minus 4 over
     denominator 2 minus 7 x minus x squared end fraction"
    -> "\\lim_{x \\to \\infty} \\frac{3 x^{2} - 4}{2 - 7 x - x^{2}}"

The descriptions follow fixed patterns ("start fraction numerator ... over denominator ... end
fraction", "square root of ... end root", "to the power of ... end exponent", "subscript ... end
subscript"...): a part with one item has no closing words ("e to the power of x", "pi over 2").

to_latex() returns None whenever a description has a word or a pattern it doesn't know, or the
result doesn't close properly: then the image is read with OCR instead (wrong text is worse than an
image). Used only for books whose format asks for it (formats.py: BARRONS.spoken_formulas).
"""

import re

# Words that start a spoken formula description (to tell them from ordinary alt texts like "Images").
SPOKEN_HINT = re.compile(
    r"\b(start fraction|over denominator|end fraction|squared|cubed|to the power of|left parenthesis|"
    r"square root of|subscript|superscript|approaches to|integral|equals|plus|minus|over|negative|"
    r"greater than|less than|prime|sine|cosine|natural log)\b")

GREEK = {
    "pi": r"\pi", "theta": r"\theta", "alpha": r"\alpha", "beta": r"\beta", "gamma": r"\gamma",
    "delta": r"\delta", "epsilon": r"\varepsilon", "eta": r"\eta", "lambda": r"\lambda", "mu": r"\mu",
    "sigma": r"\sigma", "phi": r"\phi", "rho": r"\rho", "omega": r"\omega", "tau": r"\tau",
}
CAPITAL_GREEK = {"delta": r"\Delta", "sigma": r"\Sigma", "pi": r"\Pi", "omega": r"\Omega",
                 "theta": r"\Theta", "phi": r"\Phi", "gamma": r"\Gamma", "lambda": r"\Lambda"}
FUNCTIONS = {
    "sine": r"\sin", "cosine": r"\cos", "tangent": r"\tan", "secant": r"\sec", "cosecant": r"\csc",
    "cosec": r"\csc", "cotangent": r"\cot", "sin": r"\sin", "cos": r"\cos", "tan": r"\tan",
    "sec": r"\sec", "csc": r"\csc", "cot": r"\cot", "log": r"\log", "ln": r"\ln", "arctan": r"\arctan",
    "arcsin": r"\arcsin", "arccos": r"\arccos", "lim": r"\lim", "exp": r"\exp",
}
UNIT_FRACTIONS = {
    "one-half": r"\frac{1}{2}", "one-third": r"\frac{1}{3}", "one-fourth": r"\frac{1}{4}",
    "one-fifth": r"\frac{1}{5}", "one-sixth": r"\frac{1}{6}", "one-eighth": r"\frac{1}{8}",
    "two-thirds": r"\frac{2}{3}", "three-fourths": r"\frac{3}{4}", "half": r"\frac{1}{2}",
}
# Multi-word operators (longest first). Value: LaTeX.
PHRASES = [
    ("greater than or equal to", r"\geq"), ("less than or equal to", r"\leq"),
    ("greater or equal than", r"\geq"), ("less or equal than", r"\leq"),      # (wordings of the book)
    ("rightwards double arrow", r"\Rightarrow"), ("approximately equals", r"\approx"),
    ("with respect to", ""),                                    # "... with respect to d x" -> "... d x"
    ("which implies to", r"\Rightarrow"), ("which implies", r"\Rightarrow"), ("so", r"\text{ so }"),
    ("is approximately equal to", r"\approx"), ("which equals", "="), (", which equals", "="),
    ("cubic feet per minute per minute", r"\,\frac{\text{ft}^{3}\text{/min}}{\text{min}}"),
    ("cubic feet per minute", r"\text{ ft}^{3}\text{/min}"), ("feet per minute", r"\text{ ft/min}"),
    ("feet cubed", r"\text{ ft}^{3}"), ("square feet", r"\text{ ft}^{2}"), ("feet", r"\text{ ft}"),
    ("approximately equal to", r"\approx"), ("not equal to", r"\neq"), ("divided by", r"\div"),
    ("greater than", ">"), ("less than", "<"), ("rightwards arrow", r"\to"),
    ("invisible function application", ""), ("invisible times", ""), ("horizontal ellipsis", r"\ldots"),
    ("midline horizontal ellipsis", r"\cdots"), ("natural log", r"\ln"), ("double prime", "''"),
    ("triple prime", "'''"), ("equals", "="), ("plus-or-minus", r"\pm"), ("plus", "+"), ("minus", "-"),
    ("implies to", r"\Rightarrow"), ("implies", r"\Rightarrow"), ("negative", "-"), ("times", r"\cdot"), ("and", r"\text{ and }"), ("for", r"\text{ for }"), ("ellipsis", r"\ldots"), ("comma", ","), ("semicolon", ";"),
]
ORDINALS = {"half": "2", "halves": "2", "third": "3", "thirds": "3", "fourth": "4", "fourths": "4",
            "fifth": "5", "fifths": "5", "sixth": "6", "sixths": "6", "eighth": "8", "eighths": "8"}
POSTFIX = {"squared": "^{2}", "cubed": "^{3}", "prime": "'", "factorial": "!"}
NUMBER = re.compile(r"^\d+(?:\.\d+)?$")
LETTER = re.compile(r"^[A-Za-z]$")
RELATIONS = ("equals", "greater than", "less than", "not equal to", "approximately equal to")
LINE_LABEL = re.compile(r"\s*\bLine \d+:\s*")             # "Line 1: ... Line 2: ..."
DENOMINATOR_BAR = re.compile(r"^(.+?) \\Big\|_\{(.+)\}$")    # "d x \Big|_{(x , y) = (2 , 0)}"
DIFFERENTIAL = re.compile(r"^d [A-Za-z]$")                # "d t"
INTEGRAL_TO_ROOT = re.compile(r"(\bintegral from \S+(?: \S+)? to \S+) to the (square|cube|fourth) root of")
GLUED_LETTER = re.compile(r"\b(\d+)([a-z])\b")
GLUED_NUMBER = re.compile(r"\b(of|to|over|plus|minus|times|equals)(\d)")
FUNCTION_NAME = re.compile(r"^[A-Za-z]'+$")             # f', f'' (a plain "f of x" is handled in atom)
TALL = re.compile(r"\\(frac|sum|int|prod|sqrt)")        # contents that need \left( ... \right)


def _brackets(inner: str) -> str:
    r""""f of x" -> "(x)"; tall contents get growing brackets: "f prime of pi over 6" -> f'\left(\frac{\pi}{6}\right)."""
    return rf"\left({inner}\right)" if TALL.search(inner) else f"({inner})"


class _Unknown(Exception):
    """A word or a pattern this translator doesn't know."""


def is_spoken(alt: str) -> bool:
    """Does this alt text look like a spoken formula (and not "Images" or a figure's description)?"""
    return bool(SPOKEN_HINT.search(alt)) or bool(re.fullmatch(r"[\w\s.,;=+\-]+", alt) and len(alt.split()) <= 3)


def to_latex(alt: str) -> str | None:
    """LaTeX for a spoken description, or None if it can't be translated with confidence.
    "Line 1: ... Line 2: equals ...": a formula over several lines -> an aligned equation, if every line
    is an equation."""
    lines = LINE_LABEL.split(alt.strip())
    if len(lines) > 1 and not lines[0].strip():
        rows = [_one_line(line.strip().rstrip(".").strip()) for line in lines[1:]]
        if not all(rows):
            return None
        aligned = [_align(row) for row in rows]
        if not all(aligned):
            return None
        return r"\begin{aligned} " + r" \\ ".join(aligned) + r" \end{aligned}"
    return _one_line(alt)


ALIGN_AT = re.compile(r"=|\\approx|\\leq|\\geq|<|>")


def _align(row: str) -> str | None:
    """"a = b" -> "a &= b", at the first relation (=, ≈, ≤, ≥, <, >) outside all braces (None if none)."""
    depth = 0
    for i, ch in enumerate(row):
        depth += {"{": 1, "}": -1}.get(ch, 0)
        if depth == 0 and (m := ALIGN_AT.match(row, i)):
            return row[:i] + "&" + row[i:]
    return None


def _one_line(alt: str) -> str | None:
    tokens = _tokens(alt.strip().rstrip(".").strip())        # "... per minute per minute."
    if not tokens:
        return None
    try:
        parser = _Parser(tokens)
        latex = parser.sequence(stops=())
        if parser.i != len(tokens):
            return None
    except (_Unknown, IndexError, RecursionError):
        return None
    latex = _cases(re.sub(r"\s+", " ", latex).strip())
    return latex if latex and _balanced(latex) else None


PIECEWISE = re.compile(r"^(.+?) = (.+?) \\text\{ for \} (.+?) \\text\{ and \} (.+?) \\text\{ for \} (.+)$")


def _cases(latex: str) -> str:
    """"f(x) = x^2 for x <= 1 and 2x - 1 for x > 1" -> a piecewise function (a brace with two cases)."""
    m = PIECEWISE.match(latex)
    if not m or "text" in "".join(m.groups()):
        return latex
    left, first, first_if, second, second_if = m.groups()
    return (rf"{left} = \begin{{cases}} {first} & \text{{for }} {first_if} \\ "
            rf"{second} & \text{{for }} {second_if} \end{{cases}}")


def _tokens(alt: str) -> list[str]:
    text = alt.replace("\u2009", " ").replace("\u00a0", " ")
    text = GLUED_NUMBER.sub(r"\1 \2", text)                  # "natural log of2" (a typo in the book)
    text = GLUED_LETTER.sub(r"\1 \2", text)                  # "2x plus 5" -> "2 x plus 5"
    text = INTEGRAL_TO_ROOT.sub(r"\1 of the \2 root of", text)  # "from 0 to 3 to the fourth root of" (typo)
    text = re.sub(r"([,;:])(?=\s|$)", r" \1 ", text)        # "2," -> "2 ,"
    return text.split()


def _balanced(latex: str) -> bool:
    depth = 0
    for ch in latex:
        depth += {"{": 1, "}": -1}.get(ch, 0)
        if depth < 0:
            return False
    return depth == 0 and latex.count(r"\left") == latex.count(r"\right")


class _Parser:
    def __init__(self, tokens: list[str]):
        self.t = tokens
        self.i = 0
        self.depth = 0
        self.open_exponents = 0     # "to the power of ..." being read: its "end exponent" is not ours

    # --- helpers -------------------------------------------------------------------------------
    def at(self, phrase: str) -> bool:
        words = phrase.split()
        return self.t[self.i:self.i + len(words)] == words

    def take(self, phrase: str) -> bool:
        if self.at(phrase):
            self.i += len(phrase.split())
            return True
        return False

    def expect(self, phrase: str) -> None:
        if not self.take(phrase):
            raise _Unknown(phrase)

    def at_stop(self, stops) -> bool:
        return self.i >= len(self.t) or any(self.at(s) for s in stops)

    # --- grammar -------------------------------------------------------------------------------
    def sequence(self, stops) -> str:
        """Items until one of `stops` (not consumed) or the end."""
        self.depth += 1
        if self.depth > 60:
            raise _Unknown("too deep")
        out = []
        while not self.at_stop(stops):
            out.append(self.item(stops))
        self.depth -= 1
        return " ".join(p for p in out if p)

    def closed_or_single(self, end: str, stops, relations: bool = True) -> str:
        """The body of "to the power of ...", "square root of ...", "subscript ...": up to its closing
        words (`end`) if they come before the enclosing stops; otherwise a single item (one-item bodies
        have no closing words)."""
        start = self.i
        # An exponent or a root never holds "=" or "<" here: one that seems to is unclosed, a single item.
        inner_stops = (end, *stops, *(RELATIONS if relations else ()))
        try:
            body = self.sequence(stops=inner_stops)
            if self.take(end):
                return body
        except _Unknown:
            pass
        self.i = start
        single = self.item(stops=(end, *stops), postfix=False)
        if single in ("-", "+", r"\pm") and not self.at_stop(stops):    # "e to the power of negative x"
            single += " " + self.item(stops=(end, *stops), postfix=False)
        if end in ("end root", "end exponent") and self._continues(single, root=end == "end root"):
            raise _Unknown("unclosed " + end.split()[1])
        return single

    def _has_denominator(self) -> bool:
        """Does the fraction just started have its "over denominator" (before its "end fraction")?"""
        depth = 0
        for i in range(self.i, len(self.t)):
            pair = self.t[i:i + 2]
            if pair == ["start", "fraction"]:
                depth += 1
            elif pair == ["end", "fraction"]:
                if not depth:
                    return False
                depth -= 1
            elif pair == ["over", "denominator"] and not depth:
                return True
        return True                       # no "end fraction" either: let the normal rules decide

    def _unclosed_in_denominator(self) -> bool:
        """Is the root just started (at the start of a denominator) never closed before the denominator's
        "end fraction"?"""
        fractions = roots = 0
        i = self.i
        while i < len(self.t):
            pair = self.t[i:i + 2]
            if pair == ["start", "fraction"]:
                fractions += 1
            elif pair == ["end", "fraction"]:
                if not fractions:
                    return True
                fractions -= 1
            elif pair == ["root", "of"]:
                roots += 1
            elif pair == ["end", "root"]:
                if not roots:
                    return False
                roots -= 1
            i += 1
        return False

    def _continues(self, single: str, root: bool) -> bool:
        """A root or exponent without its closing words read as one item, but it surely holds more:
        "cube root of 2 x plus 5", "2 to the power of 2 x" (a letter or number follows), "square root of 1
        plus cosine squared x" (nobody writes the root of 1). "square root of x d x" is fine."""
        nxt = self.t[self.i:self.i + 2]
        if root and single in ("0", "1"):
            return True
        if nxt and (LETTER.match(nxt[0]) or NUMBER.match(nxt[0])):
            if nxt[0] == "e" and self.at("e to the power"):          # "square root of 2 e to the power of x"
                return False
            return not (nxt[0] == "d" and len(nxt) > 1 and LETTER.match(nxt[1]))
        return False

    def item(self, stops, postfix: bool = True, fraction: bool = True) -> str:
        """One item (with what follows it: squared, prime, "over ...", subscripts...).
        fraction=False: a simple fraction's denominator (it keeps its own exponent/subscript, but a
        second "over" is not part of it)."""
        base = self.atom(stops)
        while postfix and not self.at_stop(stops):
            if self.at("over denominator"):
                break
            if self.t[self.i] in POSTFIX:
                base += POSTFIX[self.t[self.i]]
                self.i += 1
                self._end_exponent()
            elif self.at("double prime") or self.at("triple prime"):
                base += "''" if self.take("double prime") else ("'''" if self.take("triple prime") else "")
                self._end_exponent()
            elif self.take("to the power of") or self.take("to the power"):     # (a typo: no "of")
                self.open_exponents += 1
                try:
                    base += "^{" + self.closed_or_single("end exponent", stops) + "}"
                finally:
                    self.open_exponents -= 1
            elif self.take("vertical line subscript"):          # "y double prime vertical line subscript (4,4)"
                start = self.i
                below = self.sequence(stops=("end subscript", *stops))
                if not (self.take("end subscript") or self.at("end fraction")):
                    # not closed: one item ("y'' vertical line subscript (4,4) equals ..."), except inside a
                    # denominator, where it runs to the "end fraction" (moved out by DENOMINATOR_BAR)
                    self.i = start
                    below = self.closed_or_single("end subscript", stops, relations=False)
                base += r" \Big|_{" + below + "}"
            elif self.take("subscript"):
                base += "_{" + self.closed_or_single("end subscript", stops, relations=False) + "}"   # "n equals 1"
            elif self.take("superscript"):
                base += "^{" + self.closed_or_single("end superscript", stops) + "}"
            elif FUNCTION_NAME.match(base) and self.at("of"):    # "f prime of x", "g double prime of 2"
                self.i += 1
                base += _brackets(self.item(stops))
            elif fraction and self.take("over"):                 # simple fraction: "pi over 2"
                # what follows the denominator ("1 over x squared", "1 over 2 to the power of 3 over 2
                # end exponent", "a subscript n over b subscript n") belongs to the denominator
                base = r"\frac{" + base + "}{" + self.item(stops, fraction=False) + "}"
            else:
                break
        return base

    def _end_exponent(self) -> None:
        """"x squared end exponent", "f prime end exponent": these short forms are sometimes closed too."""
        if not self.open_exponents:
            self.take("end exponent")
        # "5 x squared end minus 1" (a typo in the book: "end" without "exponent")
        if self.at("end") and self.t[self.i + 1:self.i + 2] not in (["exponent"], ["root"], ["fraction"],
                                                                     ["subscript"], ["superscript"], []):
            self.i += 1

    def atom(self, stops) -> str:
        t = self.t[self.i]
        # fractions and roots
        if self.take("start fraction numerator") or self.take("fraction numerator"):
            # "start fraction numerator 36 over (2x+5)^(2/3) end fraction": no "over denominator" before its
            # "end fraction" (a typo) -> the first "over" is the fraction bar
            plain_over = not self._has_denominator()
            top = self.sequence(stops=("over",) if plain_over else ("over denominator",))
            self.expect("over" if plain_over else "over denominator")
            start = self.i
            self.denominator_start = start
            try:
                bottom = self.sequence(stops=("end fraction",))
                self.expect("end fraction")
            except _Unknown:
                # "d h over denominator d t equals ...": the book forgot "end fraction". Accepted only when
                # the denominator is a differential ("d t"): anything longer can't be told apart.
                self.i = start
                bottom = self.sequence(stops=("end fraction", "equals"))
                if not (self.at("equals") and DIFFERENTIAL.match(bottom)):
                    raise _Unknown("end fraction")
            bar = DENOMINATOR_BAR.match(bottom)
            if bar:                     # "d y over denominator d x vertical line subscript (2,0) end fraction"
                return r"\frac{" + top + "}{" + bar.group(1) + r"} \Big|_{" + bar.group(2) + "}"
            return r"\frac{" + top + "}{" + bottom + "}"
        if self.take("start fraction"):                      # "start fraction 1 over 2 end fraction"
            top = self.sequence(stops=("over",))
            self.expect("over")
            bottom = self.sequence(stops=("end fraction",))
            self.expect("end fraction")
            return r"\frac{" + top + "}{" + bottom + "}"
        if self.at("the") and any(self.t[self.i + 1:self.i + 1 + len(k.split())] == k.split()
                                  for k in ("square root of", "cube root of", "fourth root of", "absolute value of")):
            self.i += 1                                         # "the fourth root of x end root"
        if self.take("absolute value of"):                      # "the absolute value of x with respect to d x"
            # it ends before "with respect to", "plus" or a relation: "ln |x^2/(x - 3)| + C"
            inner = self.sequence(stops=("with respect to", "plus", *RELATIONS, *stops))
            return r"\left|" + inner + r"\right|" if TALL.search(inner) else f"|{inner}|"
        for kind, index in (("square root of", ""), ("cube root of", "[3]"), ("fourth root of", "[4]")):
            at_denominator = self.i == getattr(self, "denominator_start", -1)
            if self.take(kind):
                if at_denominator and self._unclosed_in_denominator():
                    # "over denominator cube root of 2 x plus 5 end fraction": no "end root", and a letter or
                    # number follows its first item -> the whole denominator. Otherwise ("square root of 3 minus
                    # 0", "square root of x left parenthesis ...") the root is one item, as anywhere else.
                    start = self.i
                    self.item(stops=("end fraction",), postfix=False)
                    nxt = self.t[self.i] if self.i < len(self.t) else ""
                    self.i = start
                    if (LETTER.match(nxt) or NUMBER.match(nxt)) and nxt != "d":   # "2 x plus 5": more follows
                        return r"\sqrt" + index + "{" + self.sequence(stops=("end fraction",)) + "}"
                return r"\sqrt" + index + "{" + self.closed_or_single("end root", stops) + "}"
        # brackets
        for left, right, l_tex, r_tex in (
                ("left parenthesis", "right parenthesis", r"\left(", r"\right)"),
                ("left square bracket", "right square bracket", r"\left[", r"\right]"),
                ("left curly bracket", "right curly bracket", r"\left\{", r"\right\}"),
                ("left curly brace", "right curly brace", r"\left\{", r"\right\}"),
                ("left angle bracket", "right angle bracket", r"\left\langle", r"\right\rangle"),
                ("left vertical line", "right vertical line", r"\left|", r"\right|")):
            if self.take(left):
                inner = self.sequence(stops=(right,))
                self.expect(right)
                if not TALL.search(inner):                   # "f(x)": plain brackets (\left adds a gap)
                    l_tex, r_tex = l_tex.replace(r"\left", ""), r_tex.replace(r"\right", "")
                return f"{l_tex}{inner}{r_tex}"
        if self.take("open vertical bar") or self.take("vertical line"):
            closing = "close vertical bar" if self.t[self.i - 1] == "bar" else "vertical line"
            inner = self.sequence(stops=(closing,))
            self.expect(closing)
            return r"\left| " + inner + r" \right|"
        # "the fraction L of 18 minus L of 12 over 18 minus 12, which equals ..." (wording of the book)
        if self.take("the fraction"):
            top = self.sequence(stops=("over", *stops))
            self.expect("over")
            bottom = self.sequence(stops=(",", "which", *stops))
            return r"\frac{" + top + "}{" + bottom + "}"
        # "... evaluated from 0 to 1", "... vertical bar from 0 to 1": the bar |_0^1 after an antiderivative
        if self.take("evaluated from") or self.take("vertical bar from"):
            low = self.sequence(stops=("to",))
            self.expect("to")
            high = self.item(stops=stops)
            return r"\Big|_{" + low + "}^{" + high + "}"
        # big operators
        if self.take("limit"):
            var = self.sequence(stops=("approaches to", "approaches"))
            if not (self.take("approaches to") or self.take("approaches")):
                raise _Unknown("limit")
            value = self.sequence(stops=("of",))
            self.expect("of")
            return r"\lim_{" + var + r" \to " + value + "}"
        for word, tex in (("integral", r"\int"), ("sum", r"\sum"), ("product", r"\prod")):
            if self.take(word):
                if self.take("from"):
                    low = self.sequence(stops=("to",))
                    self.expect("to")
                    start = self.i
                    try:
                        high = self.sequence(stops=("of",))
                        self.expect("of")
                    except _Unknown:                            # no "of": the upper limit is one item
                        self.i = start                          # ("from 0 to pi over 4 secant theta")
                        high = self.item(stops=())
                    return tex + "_{" + low + "}^{" + high + "}"
                start = self.i                                  # "integral 1 to x of ..." (no "from")
                try:
                    low = self.sequence(stops=("to", "of"))
                    self.expect("to")
                    high = self.sequence(stops=("of",))
                    self.expect("of")
                    if low and high:
                        return tex + "_{" + low + "}^{" + high + "}"
                except _Unknown:
                    pass
                self.i = start
                self.take("of")                                 # "sum of 1 over n"
                return tex
        # numbers, letters, words
        if NUMBER.match(t):
            self.i += 1
            nxt = self.t[self.i] if self.i < len(self.t) else ""
            if t.isdigit() and nxt in ORDINALS:                 # "1 third pi" -> \frac{1}{3} \pi
                self.i += 1
                return r"\frac{" + t + "}{" + ORDINALS[nxt] + "}"
            return t
        if t == "capital" and self.i + 1 < len(self.t):
            word = self.t[self.i + 1]
            if word in CAPITAL_GREEK:
                self.i += 2
                return CAPITAL_GREEK[word]
            if LETTER.match(word):
                self.i += 2
                return word.upper()
            raise _Unknown(t)
        if t in GREEK:
            self.i += 1
            return GREEK[t]
        if t == "infinity":
            self.i += 1
            return r"\infty"
        if t in UNIT_FRACTIONS:
            self.i += 1
            return UNIT_FRACTIONS[t]
        if t == "lim" and self.t[self.i + 1:self.i + 2] == ["for"]:     # "lim for x rightwards arrow c of"
            self.i += 2
            below = self.sequence(stops=("of",))
            self.expect("of")
            return r"\lim_{" + below + "}"
        if t in FUNCTIONS:
            self.i += 1
            self.take("of")                                     # "sine of x", "log of n"
            return FUNCTIONS[t]
        if self.take("natural log"):
            self.take("of")                                     # "natural log of n" -> \ln n
            return r"\ln"
        for phrase, tex in PHRASES:
            if self.take(phrase):
                return tex
        if LETTER.match(t):
            self.i += 1
            if self.at("of") and not self.at_stop(stops):      # "f of x" -> f(x)
                self.i += 1
                return t + _brackets(self.item(stops))
            return t
        if t in (",", ";", ":"):
            self.i += 1
            return t
        raise _Unknown(t)
