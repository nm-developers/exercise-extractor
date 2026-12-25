"""Card layout ("Mark for Review" books): the wording of each question as MinerU reads it.

digital_reader.py knows the layout of a card exactly (number, options A-D, figures), but it rebuilds the
formulas from loose characters, and some come out wrong (an exponent in the wrong place, a cut integral).
MinerU reads the whole page and writes formulas better, but it misreads the layout (it takes the circled
letters for pictures or for other symbols: "⑧ 1" is option B).

So the structure (numbers, options, figures) stays the one of digital_reader, and each question's text and
options are replaced by MinerU's, ONLY when both agree: the same options, the same number of figures, and
the same words and digits (the PDF's own text is the reference). Otherwise the question is left as it was.
"""

import re
from collections import Counter
from difflib import SequenceMatcher

from extractor.parser import parse_section

PARAGRAPH = "[[P]]"
MARK = re.compile(r"mark\s+for\s+review", re.IGNORECASE)
NUMBER = re.compile(r"^(\d{1,2})\.?$")
IMAGE = re.compile(r"^\[\[IMG:([\w.-]+?)(:inline)?\]\]$")
IMAGE_ANYWHERE = re.compile(r"\[\[IMG:([\w.-]+?)(?::inline)?\]\]")
END_OF_CARD = re.compile(r"^(GO ON TO THE NEXT PAGE|STOP\b|END OF (SECTION|PART)|SECTION I+\b|Section I+$)")
# How MinerU writes the circled letters. Any other lone symbol is the letter that is missing.
LETTERS = {"A": "A", "Ⓐ": "A", "B": "B", "Ⓑ": "B", "⑧": "B", "®": "B", "C": "C", "Ⓒ": "C", "ⓒ": "C", "©": "C",
           "D": "D", "Ⓓ": "D", "⑭": "D"}
CIRCLED = "Ⓐ-Ⓩⓐ-ⓩ①-⑳©®"
OPTION = re.compile(rf"^(?:\(([A-D])\)|([A-D{CIRCLED}]))(?:\s+(.*))?$")
CIRCLED_IN_MATH = re.compile(rf"^\$(\\displaystyle\s*)?([{CIRCLED}])\s*(.*)\$$")       # "$Ⓑ-\frac{6}{11}$"
ARRAY = re.compile(r"^\$(?:\\displaystyle\s*)?\\begin\{array\}\{l\}(.*)\\end\{array\}\$$")
FUNCTION = re.compile(r"\\(arcsin|arccos|arctan|sin|cos|tan|sec|csc|cot|ln|log)(?![a-zA-Z])")
AXIS_LABELS = re.compile(r"(\[\[IMG:[\w.-]+\]\])(?:\s+[–−-]?\d{1,2}(?=\s))+")      # numbers of a graph, next to it
CUT = re.compile(r"^[\s.,]*($|[a-z])")               # a question that starts with nothing, or in the middle of a sentence
TEXT_IN_MATH = re.compile(r"\\text\s*\{\s*([^{}]*?)\s*\}")
ONLY_RAISED = re.compile(r"^\$(?:\\displaystyle\s*)?\^\{([^{}]*)\}\$$")
FOOTER = re.compile(r"G+O+G*O*\s+O+N+O*N*\s+T+O+T*O*\s+T+H+E+.*$")


def improve(exercises, pages: dict[int, list[str]], formula_characters: dict[str, str] | None = None):
    """Put MinerU's wording in the exercises. `pages`: page number -> MinerU's lines of that page
    (mineru_reader.markdown_to_text). `formula_characters`: the pictures that are formulas digital_reader could
    not rebuild (not figures) and the characters printed in them.
    Returns {exercise position: [what was left as it was, with the reason]} ([] = fully replaced)."""
    formula_characters = formula_characters or {}
    report = {}
    spilled = ""                 # start of a question that digital_reader left at the end of the one before
    cards = [card_lines(pages.get(ex.page, []), ex.number) for ex in exercises]
    for k, (ex, lines) in enumerate(zip(exercises, cards)):
        following = "\n".join(cards[k + 1]) if k + 1 < len(cards) else ""
        if lines:
            report[k], spilled = _replace(ex, lines, spilled, following, formula_characters)
        else:
            report[k], spilled = ["not found on the page"], ""
        # (the formula pictures that MinerU's text replaced)
        shown = set(IMAGE_ANYWHERE.findall(" ".join([ex.context, ex.text, *ex.choices.values()])))
        ex.images = [i for i in ex.images if i in shown or i not in formula_characters]
    return report


def card_lines(lines: list[str], number: int) -> list[str]:
    """MinerU's lines of question `number`: from its "Mark for Review" to the next question's."""
    starts = []                                      # (number, line where the card starts, line after its title)
    for i, line in enumerate(lines):
        if not MARK.search(line):
            continue
        before = MARK.split(line)[0].strip(" .#")
        if NUMBER.match(before):                     # "1 Mark for Review"
            starts.append((int(before.rstrip(".")), i, i + 1))
            continue
        for j in range(i - 1, max(i - 6, -1), -1):   # the number is a few lines above, before a picture of it
            if lines[j] == PARAGRAPH or IMAGE.match(lines[j]):
                continue
            if m := NUMBER.match(lines[j]):
                starts.append((int(m.group(1)), j, i + 1))
            break
    for k, (n, _, first) in enumerate(starts):
        if n == number:
            last = starts[k + 1][1] if k + 1 < len(starts) else len(lines)
            end = next((i for i in range(first, last) if END_OF_CARD.match(lines[i])), last)
            return lines[first:end]
    return []


def _replace(ex, lines: list[str], spilled: str, following: str, formulas: dict[str, str]) -> tuple[list[str], str]:
    """Replace what MinerU confirms (the statement and the options are checked apart). `following`: MinerU's
    next question. Returns the problems and the characters that digital_reader left at the end of this
    question but belong to the next one."""
    problems, rest = [], ""
    letters = list(ex.choices)
    statement, options = lines, {}
    if letters:
        parts = _split_options(_unpack(lines, letters), letters)
        if not parts:
            return ["options not recognized"], ""
        statement, options = parts

    text = _figures(_parse(statement), ex.text, formulas)
    if text is None:
        problems.append("text: different figures")
    else:
        old, after = f"{ex.text} {spilled}", "" if letters else following
        if why := _disagree(old, text, formulas, after, spilled):
            problems.append(f"text: {why}")
        else:
            rest = _spill(old, text, formulas, after)
            ex.text = text

    choices = {}
    for letter in letters:
        old, new = ex.choices[letter], _figures(_parse(options[letter]), ex.choices[letter], formulas)
        after = following if letter == letters[-1] else ""
        if new is None:
            problems.append(f"option {letter}: different figures")
        elif why := _disagree(old, new, formulas, after):
            problems.append(f"option {letter}: {why}")
        else:
            choices[letter] = new
            rest = _spill(old, new, formulas, after)
    # All the options or none: they were told apart by their order, so one that doesn't fit makes all doubtful.
    if len(choices) == len(letters) and not _mixed(ex.choices, choices, formulas):
        ex.choices = choices
    elif len(choices) == len(letters):
        problems.append("options: could be in another order")
    return problems, rest


def _parse(lines: list[str]) -> str:
    """The lines joined and cleaned exactly as the parser does with every other question."""
    found = parse_section([(1, "1. \n" + "\n".join(lines))])
    if len(found) != 1 or found[0].choices:
        return ""
    text = TEXT_IN_MATH.sub(r"\\text{ \1 }", found[0].text.strip())   # "\text {If}g(x)": the words keep their spaces
    text = ONLY_RAISED.sub(r"$\1$", text)                             # "$^{-5}$" (the minus read as raised): -5
    return re.sub(r"\b1n(?=\s*\d)", "ln", text)                       # "1n 2": ln 2


def _unpack(lines: list[str], letters: list[str]) -> list[str]:
    """Options that MinerU wrote inside a formula ("$Ⓑ-\\frac{6}{11}$", or the four in one array), one per line."""
    out: list[str] = []
    for line in lines:
        if m := ARRAY.match(line):
            rows = [r.strip() for r in _rows(m.group(1)) if r.strip()]
            if rows and all(re.match(rf"[{CIRCLED}]", r) for r in rows):
                for r in rows:
                    out += [r[0] + f" ${r[1:].strip()}$", PARAGRAPH]
                continue
            marks = [i for i, l in enumerate(out) if (o := OPTION.match(l)) and not o.group(3)]
            if len(rows) == len(letters) == len(marks) and all(l == PARAGRAPH for l in out[marks[0] + 1:]
                                                               if not OPTION.match(l)):
                for i, r in zip(marks, rows):        # the four letters alone, then the four formulas
                    out[i] += f" ${r}$"
                continue
        if m := CIRCLED_IN_MATH.match(line):
            line = f"{m.group(2)} ${m.group(3)}$"
        out.append(line)
    return out


def _rows(latex: str) -> list[str]:
    """The rows of an array ("a\\\\b"), not those of an array inside it."""
    rows, depth, start = [], 0, 0
    for m in re.finditer(r"\\begin\{|\\end\{|\\\\", latex):
        if m.group(0) == "\\\\":
            if depth == 0:
                rows.append(latex[start:m.start()])
                start = m.end()
        else:
            depth += 1 if "begin" in m.group(0) else -1
    return rows + [latex[start:]]


def _split_options(lines: list[str], letters: list[str]):
    """(statement lines, {letter: its lines}) or None."""
    marks = []                                       # (line, letter or "?", rest of the line)
    for i, line in enumerate(lines):
        if m := OPTION.match(line):
            marks.append((i, LETTERS.get(m.group(1) or m.group(2), "?"), m.group(3) or ""))
    marks = marks[-len(letters):]
    if len(marks) == len(letters):
        names = [name for _, name, _ in marks]
        missing = [l for l in letters if l not in names]
        if names.count("?") == 1 and len(missing) == 1:
            names[names.index("?")] = missing[0]
        if sorted(names) == sorted(letters):
            ends = [i for i, _, _ in marks[1:]] + [len(lines)]
            return lines[:marks[0][0]], {name: ([rest] if rest else []) + lines[i + 1:end]
                                         for name, (i, _, rest), end in zip(names, marks, ends)}
    # Each circled letter became a small picture: they come in order (checked later against the PDF's options).
    badges = [i for i, line in enumerate(lines) if (m := IMAGE.match(line)) and m.group(2)]
    if len(badges) == len(letters):
        ends = badges[1:] + [len(lines)]
        return lines[:badges[0]], {l: lines[i + 1:end] for l, i, end in zip(letters, badges, ends)}
    return None


def _figures(text: str, old: str, formulas: dict[str, str]) -> str | None:
    """MinerU's text with the figures of digital_reader (cut from the PDF, sharper and complete) in place of
    MinerU's. None if they don't have the same number of figures."""
    figures = [i for i in IMAGE_ANYWHERE.findall(old) if i not in formulas]
    if len(figures) != len(IMAGE_ANYWHERE.findall(text)):
        return None
    ids = iter(figures)
    return IMAGE_ANYWHERE.sub(lambda m: f"[[IMG:{next(ids)}]]", text)


# --- Is it the same text? -------------------------------------------------------------

def _printed(text: str, formulas: dict[str, str]) -> str:
    """The printed letters, digits and = + signs: no LaTeX commands, no spaces."""
    text = AXIS_LABELS.sub(r"\1 ", text)
    text = IMAGE_ANYWHERE.sub(lambda m: f" {formulas.get(m.group(1), '')} ", text)
    text = FOOTER.sub("", text)
    text = re.sub(r"(?<=[a-z])9(?=\s*\()", "", text)                               # ("f9(x)": f'(x))
    text = re.sub(r"(\\lim_\{[^}]*\})m(?![a-z])", r"\1", text)                   # ("lim" read as "lim" + "m")
    text = re.sub(r"\\(text|mathrm|operatorname|mathbf|mathit)(?![a-zA-Z])", "", text)
    text = FUNCTION.sub(r" \1 ", text)
    text = re.sub(r"\\(begin|end)\{[^}]*\}(\{[^}]*\})?|\\[a-zA-Z]+", " ", text)
    text = text.replace("1n", "ln").lower().replace("lim", "")                     # (the PDF writes "1n" for ln)
    return re.sub(r"\++", "+", re.sub(r"[^a-z0-9=+]", "", text))


def _characters(text: str, formulas: dict[str, str]) -> Counter:
    return Counter(_printed(text, formulas))


def _difference(old: str, new: str, formulas: dict[str, str]) -> tuple[Counter, Counter]:
    """(characters only in the old text, only in the new one)."""
    a, b = _characters(old, formulas), _characters(new, formulas)
    if any(i in formulas for i in IMAGE_ANYWHERE.findall(old)):       # (formula pictures: their signs are unknown)
        for sign in "=+":
            a.pop(sign, None)
            b.pop(sign, None)
    return a - b, b - a


def _spill(old: str, new: str, formulas: dict[str, str], following: str) -> str:
    """The characters at the end of the old text that belong to the next question ("" if none)."""
    lost, added = _difference(old, new, formulas)
    if not following or added or not lost or lost - _characters(following, formulas):
        return ""
    return "".join(lost.elements())


def _disagree(old: str, new: str, formulas: dict[str, str], following: str = "",
              spilled: str = "") -> str:
    """Why MinerU's text can't be the text printed in the PDF ("" if it can): the same digits, and the same
    letters (all of them in a short text; a few may differ in a long one). `following`: the next question,
    whose start may be at the end of the old text. `spilled`: what the question before had of this one."""
    if not new:
        return "empty"
    lost, added = _difference(old, new, formulas)
    if spilled or CUT.match(old):                    # (part of the old text was a formula picture, or is missing)
        lost, added = (Counter({c: n for c, n in x.items() if c not in "=+"}) for x in (lost, added))
        if not lost and CUT.match(old):              # its start is missing: MinerU has all the rest, and the start
            return ""
    fractions = new.count("\\frac")
    if _spill(old, new, formulas, following):
        lost, fractions = Counter(), fractions + following.count("\\frac")
    if any(c.isdigit() for c in lost + added):
        return "different digits"
    if sum((lost + added).values()) > len(_printed(new, formulas)) // 25:
        return "different characters"
    if "\n|" not in new and fractions < old.count("\\frac"):   # (a table is often misread as fractions)
        return "a fraction is missing"
    return ""


def _mixed(old: dict[str, str], new: dict[str, str], formulas: dict[str, str]) -> bool:
    """Two options with the same characters ("-11/6" and "-6/11"): is the new one closer to the other's?"""
    like = lambda a, b: SequenceMatcher(None, _printed(a, formulas), _printed(b, formulas), autojunk=False).ratio()
    for x in new:
        for y in new:
            if x < y and _characters(new[x], formulas) == _characters(new[y], formulas) \
                    and like(new[x], old[y]) + like(new[y], old[x]) > like(new[x], old[x]) + like(new[y], old[y]):
                return True
    return False
