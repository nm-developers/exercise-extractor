"""Exercises checked by hand, used as solved examples for the model (few-shot prompting).

The model has no memory: every question is separate. So, for each exercise to categorize, the
prompt includes the most similar exercises whose unit and topic were checked by hand in the viewer
(python -m viewer --edit), with their correct topic, and the model's earlier wrong answer if there
was one. The more exercises are checked, the better the examples get.

Examples come from every extractor .json in the output folder (and its subfolders) of the same
course. Free-response questions split into items (a), (b)... give one example per checked item (the
shared introduction + the item, with the item's topic). Similarity is simple word matching (TF-IDF
cosine, 0 to 1): no extra model is needed. Examples less similar than MIN_SIMILARITY are not shown;
if none is similar enough, the prompt has no examples.
"""

import json
import math
import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from categorizer.figures import images_folder, with_figures
from categorizer.reference import Course, find_course
from extractor.items import checked_version, item_letters, item_text, question_text, split_question

DEFAULT_EXAMPLES = 8          # examples shown to the model for each exercise
MIN_SIMILARITY = 0.2          # examples less similar than this (TF-IDF cosine, 0 to 1) are not shown
MAX_EXAMPLE_TEXT = 500        # characters of each example's exercise text
UNDEFINED = "Undefined"       # "fits no topic" in the viewer: not usable as an example
TOKEN = re.compile(r"\\[a-zA-Z]+|[a-zA-Z]{3,}")     # words and LaTeX commands (\int, \frac, \lim...)
STOP_WORDS = set("""the and for that this with from are was were which what when where then than
there their these those has have had will would can could should into onto over under value values
following function functions find given let each also only such its are not but all any one two""".split())


@dataclass
class Example:
    book: str                 # file name of the book's .json
    section: str
    part: str
    number: int
    text: str                 # exercise text shown to the model
    topic: str                # correct topic number, e.g. "8.9"
    predicted: str            # model's first topic number ("" if none)
    item: str = ""            # free response: the item letter ("a", "b"...); "" for a whole exercise

    def identity(self) -> tuple:
        return self.book, self.section, self.part, self.number, self.item


def exercise_text(ex, folder: Path | None = None) -> str:
    """Question (with context and options) as plain text, as checked by hand (the corrected statement, if
    any). `ex` is an Exercise or a dict. `folder`: the book's images folder, for the figure descriptions."""
    checked = checked_version(ex)
    parts = [checked.context, checked.text]
    parts += [f"({letter}) {choice}" for letter, choice in checked.choices.items()]
    return with_figures(" ".join(p for p in parts if p), folder).strip()


def item_example_text(ex, letter: str, folder: Path | None = None) -> str:
    """One item of a free-response question as plain text: context, shared introduction and the item."""
    stem, items = split_question(ex)
    text = " ".join(p for p in [checked_version(ex).context, item_text(stem, items.get(letter, ""))] if p)
    return with_figures(text, folder).strip()


def _number(course: Course, label: str) -> str:
    """"8.9 Volume with Disc Method..." -> "8.9" (only official topics)."""
    number = label.split(" ", 1)[0] if label else ""
    return number if number in course.topics else ""


def collect(folder: Path, course: Course, courses: dict) -> tuple[list[Example], int]:
    """All exercises of this course with a checked topic, in every .json under `folder`.
    Returns (examples, number of books they come from). Identical exercises are kept once."""
    examples, books, seen = [], set(), set()
    for path in sorted(folder.rglob("*.json")):
        if any(part.startswith(".") or part == "raw_exercises" for part in path.relative_to(folder).parts):
            continue                                   # caches and raw exercises
        if find_course(courses, path.parent.name, path.stem) is not course:
            continue
        try:
            sections = json.loads(path.read_text(encoding="utf-8"))
            figures = images_folder(path)
            for section in sections:
                for ex in section.get("exercises", []):
                    letters = item_letters(ex)
                    if letters:                        # free response: one example per checked item
                        checked, predicted = ex.get("items_checked") or {}, ex.get("items") or {}
                        found = [(letter, _number(course, (checked.get(letter) or {}).get("topic_checked", "")),
                                  item_example_text(ex, letter, figures),
                                  _number(course, (predicted.get(letter) or {}).get("topic", "")))
                                 for letter in letters]
                    else:
                        found = [("", _number(course, ex.get("topic_checked", "")), exercise_text(ex, figures),
                                  _number(course, ex.get("topic", "")))]
                    for letter, topic, text, guess in found:
                        if not topic or (text, topic) in seen:
                            continue                   # not checked / "Undefined", or a copy of the same book
                        seen.add((text, topic))
                        books.add(path.stem)
                        examples.append(Example(path.name, section.get("title", ""), ex.get("part", ""),
                                                ex.get("number", 0), text, topic, guess, letter))
        except (ValueError, TypeError, AttributeError):
            continue                                   # not an extractor result
    return examples, len(books)


class ExampleFinder:
    """Finds the checked examples most similar to an exercise (TF-IDF cosine similarity)."""

    def __init__(self, examples: list[Example], course: Course, count: int = DEFAULT_EXAMPLES,
                 min_similarity: float = MIN_SIMILARITY):
        self.examples = examples
        self.course = course
        self.count = count
        self.min_similarity = min_similarity
        self.asked = self.without = 0          # exercises asked about / of them, with no similar example
        documents = [_tokens(e.text) for e in examples]
        frequency = Counter(token for tokens in documents for token in set(tokens))
        total = len(documents)
        self._idf = {t: math.log((1 + total) / (1 + f)) + 1 for t, f in frequency.items()}
        self._vectors = [self._vector(tokens) for tokens in documents]

    def similar(self, text: str, exclude: tuple | None = None) -> list[Example]:
        """The `count` most similar examples, only those at least `min_similarity` similar (none at all if
        nothing is similar enough). `exclude`: identity (book, section, part, number, item) of the exercise
        itself, so it never sees its own answer (used by --evaluate)."""
        self.asked += 1
        if not self.examples or self.count <= 0:
            self.without += 1
            return []
        query = self._vector(_tokens(text))
        scored = [(_cosine(query, vector), i) for i, vector in enumerate(self._vectors)
                  if self.examples[i].identity() != exclude and self.examples[i].text != text]
        scored = [(score, i) for score, i in scored if score >= self.min_similarity]
        scored.sort(key=lambda pair: (-pair[0], pair[1]))
        self.without += not scored
        return [self.examples[i] for _, i in scored[:self.count]]

    def prompt(self, examples: list[Example]) -> str:
        """The examples as text for the model."""
        if not examples:
            return ""
        lines = ["Solved examples (topics checked by a teacher):"]
        for k, e in enumerate(examples, 1):
            text = e.text if len(e.text) <= MAX_EXAMPLE_TEXT else e.text[:MAX_EXAMPLE_TEXT] + "..."
            line = f"{k}. {text}\n   Correct topic: {self.course.topics[e.topic].label}"
            if e.predicted and e.predicted != e.topic:
                line += f"  (a model wrongly answered {self.course.topics[e.predicted].label})"
            lines.append(line)
        return "\n".join(lines)

    def _vector(self, tokens: list[str]) -> dict[str, float]:
        counts = Counter(tokens)
        return {t: c * self._idf.get(t, 0.0) for t, c in counts.items() if t in self._idf}


def _tokens(text: str) -> list[str]:
    return [t.lower() for t in TOKEN.findall(text) if t.lower() not in STOP_WORDS]


def _cosine(a: dict, b: dict) -> float:
    if not a or not b:
        return 0.0
    dot = sum(v * b.get(k, 0.0) for k, v in a.items())
    norm = math.sqrt(sum(v * v for v in a.values())) * math.sqrt(sum(v * v for v in b.values()))
    return dot / norm if norm else 0.0
