"""Steps 2–4: turn the raw text of a section into individual exercises.

Works on plain text only (no PDF code here), so it is easy to test.
"""

import re

from extractor.models import Exercise

# "12. Some question..." or just "12." at the start of a line.
# A comma is also accepted because OCR often reads the period as one ("4, An ideal gas...").
EXERCISE_START = re.compile(r"^(\d{1,3})[.,]\s*(.*)$")

# "(A) answer" at the start of a line (multiple-choice option).
CHOICE_START = re.compile(r"^\(([A-E])\)\s*(.*)$")

# "(a) ..." at the start of a line (sub-part of a free-response question).
SUBPART_START = re.compile(r"^\([a-z]\)")

# Part headings: "Section I", "SECTION II", "Section I: Multiple Choice", "SECTION I, Part A"
# (but not long sentences like "Section I of this examination contains...").
# OCR variants are accepted too: "Section Il" / "Section |" (lowercase L or | instead of I).
PART_HEADING = re.compile(r"^section\s+(i{1,3}|iv|v|[il|]{1,3})\s*(?:[:,\]].*)?$", re.IGNORECASE)

# "SECTION I, Part B": a sub-part of the same section; its numbering continues (29, 30...).
SUBPART_LABEL = re.compile(r",\s*part\s+[a-z]\b", re.IGNORECASE)

# "END OF PART A, SECTION I" / "END OF SECTION I" / "END OF EXAM": what follows (instructions for the next part)
# is not part of any exercise, until the next exercise or part heading.
END_MARKER = re.compile(r"^end of (?:part|section|exam)\b", re.IGNORECASE)

PARAGRAPH_MARKER = "[[P]]"     # pdf_reader puts this line between paragraphs

# Marker that pdf_reader puts where an image appears: "[[IMG:p27_1]]".
IMAGE_MARKER = re.compile(r"^\[\[IMG:([\w.-]+)(:inline)?\]\]$")   # ":inline" = formula-sized image

# Headings in answer sections after which the numbering starts again at 1.
RESTART_HEADING = re.compile(r"^(answer key|explanations)$", re.IGNORECASE)

# Answer pages: "ANSWERS AND EXPLANATIONS TO SECTION II" starts the answers of that part (read as "Section II").
ANSWER_PART_HEADING = re.compile(r"^answers?\b.*\bsection\s+(i{1,3}|iv|v|[il|]{1,3})\s*[:.]?$", re.IGNORECASE)

# Answer pages: an answer that starts with its option letter ("19. D The derivative..."): with it, one
# missing number is skipped (OCR lost "18."), instead of reading nothing more.
# "Section II Free-Response", "Section I Multiple-Choice": a part heading without a colon (Barron's answers).
NAMED_PART_HEADING = re.compile(r"^section\s+(i{1,3}|iv|v)\s+(?:free|multiple)[\s-]*(?:response|choice)s?\s*$",
                                re.IGNORECASE)

# The exam an answer belongs to, before its number: "AB/BC 1.(a)", "AB 2.", "BC 5." (Barron's).
EXAM_PREFIX = re.compile(r"^(?:AB\s*/\s*BC|AB|BC)\s+(?=\d{1,2}[.,])")

ANSWER_WITH_LETTER = re.compile(r"^\(?[A-E]\)?(?:[\s.:]|$)")
LETTERED = tuple(f"({c})" for c in "ABCDE")       # "(A)Use the..." (no space: Barron's)

# Shared text for several questions: "Questions 5 and 6 refer to the following material."
SHARED_CONTEXT = re.compile(r"^questions?\s+(\d+)\s*(?:and|-|–|through|to)\s*(\d+)\s+refer", re.IGNORECASE)

# Lines that are never part of an exercise.
NOISE = re.compile(
    r"^(click here to download|solutions can be found|stop$|go on to the next page|answers and explanations\b)",
    re.IGNORECASE,
)

ROMAN = ["i", "ii", "iii", "iv", "v", "vi", "vii", "viii", "ix", "x"]


class _State:
    """Everything the parser needs to remember while reading line by line."""

    def __init__(self):
        self.exercises: list[Exercise] = []
        self.part_index: list[int] = []        # part of each finished exercise (parallel list)
        self.parts: list[tuple[str, str]] = [] # (roman numeral, heading text)
        self.current: Exercise | None = None
        self.current_choice: str | None = None
        self.in_subpart = False                # inside "(a)", "(b)"... of the current exercise
        self.sub_counter = 0                   # last numbered sub-item inside that sub-part
        self.context_lines: list[str] = []
        self.context_range: tuple[int, int] | None = None
        self.collecting_context = False
        self.context_images: list[str] = []    # images inside a "Questions X and Y refer to..." block
        self.pending_images: list[str] = []    # images waiting for the next exercise
        self.images_to_current = False
        self.skipping = False                  # after "END OF PART A...": skip the instructions
        self.subpart: str | None = None        # "SECTION I, Part B" label for the next exercises
        self.subpart_index: list[str | None] = []  # sub-part label of each finished exercise
        self.pending_heading: tuple[str, str] | None = None  # same part heading again, during an exercise
        self.answer_gaps = False               # answers that skip numbers (see parse_section)
        self.prefixed = False                  # the current line started with "AB", "BC" or "AB/BC"
        self.shared_context: re.Pattern | None = None   # the book format's own shared-context start

    @property
    def part_id(self) -> int:
        return len(self.parts) - 1

    def finish_current(self):
        if self.current is not None:
            self.current.text = _clean(self.current.text)
            self.current.choices = {k: _clean(v) for k, v in self.current.choices.items()}
            self.exercises.append(self.current)
            self.part_index.append(self.part_id)
            self.subpart_index.append(self.subpart)
        self.current, self.current_choice = None, None
        self.in_subpart, self.sub_counter = False, 0

    def expected_number(self) -> int:
        if self.current is not None:
            return self.current.number + 1
        previous = [e.number for e, p in zip(self.exercises, self.part_index) if p == self.part_id]
        return previous[-1] + 1 if previous else 1


def parse_section(pages: list[tuple[int, str]], images_to_current: bool = False,
                  answer_gaps: bool = False, shared_context: re.Pattern | None = None) -> list[Exercise]:
    """Split the pages of one exercise section into Exercise objects.

    images_to_current=True (used for answers): an image always belongs to the item it appears in;
    "Answers and Explanations to Section II" starts part II; and if one answer number is missing
    ("17. B ...", then "19. D ..."), the next one is still read.
    answer_gaps=True (answers of some formats, e.g. Barron's): answers may skip any number of
    questions ("1.(A)...", then "6.(B)...": the others are given elsewhere), and a number may follow
    the exam's name ("AB/BC 1.(a)...", "BC 5.").
    shared_context: another way a book starts a text shared by several questions (from the book's
    format), besides "Questions 5 and 6 refer to...": e.g. Barron's "Questions 9 and 10. Use the...".
    """
    s = _State()
    s.images_to_current = images_to_current
    s.answer_gaps = answer_gaps
    s.shared_context = shared_context

    for page_number, text in pages:
        for raw_line in text.splitlines():
            line = raw_line.strip()
            if images_to_current and (m := ANSWER_PART_HEADING.match(line)):
                line = f"Section {m.group(1)}"     # (before NOISE, which drops "Answers and explanations...")
            s.prefixed = False
            if answer_gaps and (m := EXAM_PREFIX.match(line)):
                line, s.prefixed = line[m.end():], True
            if answer_gaps and (m := NAMED_PART_HEADING.match(line)):
                line = f"Section {m.group(1)}"          # "Section II Free-Response" (no colon)
            if line and not NOISE.match(line):
                _handle_line(s, line, page_number)

    s.finish_current()
    return _resolve_parts(s)


def _handle_line(s: _State, line: str, page_number: int) -> None:
    # Paragraph break (from pdf_reader): kept in the exercise's text, ignored everywhere else.
    if line == PARAGRAPH_MARKER:
        if s.current is not None and s.current_choice is None and not s.skipping:
            s.current.text += "\n" + PARAGRAPH_MARKER
        return

    # "END OF PART A, SECTION I": the current exercise ends; skip the next part's instructions.
    if END_MARKER.match(line):
        s.finish_current()
        s.collecting_context = False
        s.pending_images = []
        s.skipping = True
        return
    if s.skipping:
        m = EXERCISE_START.match(line)
        if not (PART_HEADING.match(line) or (m and int(m.group(1)) == s.expected_number())):
            return
        s.skipping = False

    # 0. An image. It belongs to the shared context, to the current exercise (if it appears
    #    in the question text), or to the NEXT exercise (if it appears after the current one's
    #    options: figures usually come right before their question, "...in the figure above").
    if m := IMAGE_MARKER.match(line):
        if s.collecting_context:
            s.context_images.append(m.group(1))
        elif s.current is not None and (s.current_choice is None or s.images_to_current or m.group(2)
                                        or not s.current.choices[s.current_choice].strip()):
            # (a formula-sized image after an option letter, or an option with no text, is that option)
            s.current.images.append(m.group(1))
            marker = f"[[IMG:{m.group(1)}]]"   # keep the image's position in the text
            if s.current_choice:
                s.current.choices[s.current_choice] += f" {marker}"
            else:
                s.current.text += f"\n{marker}"
        elif s.images_to_current and s.current is None:
            pass        # explanations: an image before the first answer (answer key, chapter opener) is dropped
        else:
            s.pending_images.append(m.group(1))
        return

    # 1. New part ("Section I: Multiple Choice") -> numbering restarts.
    if m := PART_HEADING.match(line):
        numeral = _roman(m.group(1))
        if SUBPART_LABEL.search(line) and s.parts and s.parts[-1][0] == numeral:
            # "SECTION I, Part B" right after Section I: same section, numbering continues;
            # the next exercises get this label. Its instructions follow: skip them.
            if s.current is None and s.expected_number() == 1:
                s.pending_images = []          # no exercise yet: images before it belong to the instructions
            s.finish_current()
            s.collecting_context = False
            s.subpart = line
            s.skipping = True
            return
        if s.current is not None and s.parts and s.parts[-1][0] == numeral and not s.skipping:
            # The same heading again in the middle of the exercises: a running page header ("Section I"
            # on every page), or a real restart (after numbered instructions). The next number decides.
            s.pending_heading = (numeral, line)
            return
        s.pending_heading = None
        _start_part(s, (numeral, line))
        return

    # 1b. "ANSWER KEY" / "EXPLANATIONS": numbering restarts at 1 inside the same part.
    #     Recorded as a repeat of the current part, so only the last run (the explanations) is kept.
    if RESTART_HEADING.match(line):
        s.finish_current()
        s.collecting_context = False
        s.parts.append(s.parts[-1] if s.parts else ("", ""))
        return

    # 2. Start of a shared-context block ("Questions 5 and 6 refer to...").
    if (m := SHARED_CONTEXT.match(line)) or (s.shared_context and (m := s.shared_context.match(line))):
        s.finish_current()
        s.context_range = (int(m.group(1)), int(m.group(2)))
        s.context_lines = [line]
        s.context_images = []
        s.collecting_context = True
        return

    # 3. A numbered line: either a sub-item (i, ii, iii written as 1, 2, 3) or a new exercise.
    if m := EXERCISE_START.match(line):
        number, rest = int(m.group(1)), m.group(2)
        is_subitem = s.current is not None and s.in_subpart and rest and number == s.sub_counter + 1
        if s.pending_heading:
            heading, s.pending_heading = s.pending_heading, None
            if not is_subitem and number == 1 != s.expected_number():   # numbering restarts: a real heading
                _start_part(s, heading)
                is_subitem = False
        if is_subitem:
            s.sub_counter = number
            s.current.text += f"\n{ROMAN[number - 1] if number <= len(ROMAN) else number}. {rest}"
            return
        missing_one = (s.images_to_current and number == s.expected_number() + 1 and s.current is not None
                       and bool(ANSWER_WITH_LETTER.match(rest)))
        skipped = (s.answer_gaps and number > s.expected_number()
                   and (s.prefixed or bool(ANSWER_WITH_LETTER.match(rest)) or rest.startswith(LETTERED)))
        if number == s.expected_number() or missing_one or skipped:
            s.finish_current()
            s.collecting_context = False
            context = ""
            if s.context_range and s.context_range[0] <= number <= s.context_range[1]:
                context = _clean(" ".join(s.context_lines))
            part = s.parts[s.part_id][1] if s.parts else ""
            images = (list(s.context_images) if context else []) + s.pending_images
            s.pending_images = []
            s.current = Exercise(number=number, text=rest, part=part, page=page_number, context=context,
                                 images=images)
            return

    # 4. Lines of a shared-context block.
    if s.collecting_context:
        s.context_lines.append(line)
        return

    # 5. Text before the first exercise (instructions, headings...).
    if s.current is None:
        return

    # 6. Content of the current exercise.
    if m := CHOICE_START.match(line):
        s.current_choice = m.group(1)
        s.current.choices[s.current_choice] = m.group(2)
    elif s.current_choice:
        s.current.choices[s.current_choice] += " " + line
    else:
        if SUBPART_START.match(line):
            s.in_subpart, s.sub_counter = True, 0
        s.current.text += "\n" + line


def _start_part(s: _State, heading: tuple[str, str]) -> None:
    """A new part ("Section I: Multiple Choice"): numbering restarts."""
    s.finish_current()
    s.subpart = None
    s.collecting_context = False
    s.pending_images = []                  # images before a section heading are not exercise figures
    s.parts.append(heading)


def _resolve_parts(s: _State) -> list[Exercise]:
    """If the same part heading appears several times in a row (e.g. "SECTION I" on the
    instructions page and again before the questions), keep only the exercises found after
    the LAST one — the earlier "exercises" were numbered instructions.
    Also give every exercise the most descriptive heading of its part."""
    if not s.parts:
        return s.exercises

    # Group consecutive headings with the same numeral.
    group_of: list[int] = []
    group_names: list[str] = []
    for i, (roman, name) in enumerate(s.parts):
        if i > 0 and roman == s.parts[i - 1][0]:
            group_of.append(group_of[-1])
            if len(name) > len(group_names[-1]):
                group_names[-1] = name
        else:
            group_of.append(len(group_names))
            group_names.append(name)

    last_heading_of_group = {}
    for i, g in enumerate(group_of):
        last_heading_of_group[g] = i

    result = []
    for exercise, p, subpart in zip(s.exercises, s.part_index, s.subpart_index):
        if p == -1:
            result.append(exercise)  # exercises before any heading
            continue
        g = group_of[p]
        if p == last_heading_of_group[g]:
            exercise.part = subpart or group_names[g]
            result.append(exercise)
    return result


def _roman(numeral: str) -> str:
    """Normalize a section numeral, fixing OCR look-alikes: "Il" -> "ii", "|" -> "i"."""
    return numeral.lower().replace("l", "i").replace("|", "i")


def _clean(text: str) -> str:
    """Join lines broken by the PDF layout, but start a new line at each paragraph (as in the book)
    and at sub-parts like (a), (b), i., ii."""
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    out: list[str] = []
    new_paragraph = False
    for line in lines:
        if line == PARAGRAPH_MARKER:
            new_paragraph = True
            continue
        starts_subpart = re.match(r"^(\([a-z]\)|[ivx]+\.)(\s|$)", line)
        if out and not starts_subpart and not new_paragraph:
            out[-1] += " " + line
        else:
            out.append(line)
        new_paragraph = False
    # A line break of the layout before an exponent/index: "(x − 2) $^{\frac{2}{3}}$" -> "(x − 2)$^{...}$"
    return re.sub(r"[ \t]+(?=\$[\^_]\{)", "", "\n".join(out))
