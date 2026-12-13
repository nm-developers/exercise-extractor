"""Exercises checked by hand, used as solved examples for the model (few-shot prompting).

The model has no memory: every question is separate. So, for each exercise to categorize, the
prompt includes the most similar exercises whose unit and topic were checked by hand in the viewer
(python -m viewer --edit), with their correct topic, and the model's earlier wrong answer if there
was one. The more exercises are checked, the better the examples get.

Examples come from every extractor .json in the output folder (and its subfolders) of the same
course. Similarity is simple word matching (TF-IDF): no extra model is needed.
"""

import json
import math
import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from categorizer.reference import Course, find_course

DEFAULT_EXAMPLES = 8          # examples shown to the model for each exercise
MAX_EXAMPLE_TEXT = 500        # characters of each example's exercise text
UNDEFINED = "Undefined"       # "fits no topic" in the viewer: not usable as an example
IMAGE_MARKER = re.compile(r"\[\[IMG:[^\]]*\]\]")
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

    def identity(self) -> tuple:
        return self.book, self.section, self.part, self.number


def exercise_text(ex) -> str:
    """Question (with context and options) as plain text. `ex` is an Exercise or a dict."""
    get = (lambda k, d="": ex.get(k, d)) if isinstance(ex, dict) else (lambda k, d="": getattr(ex, k, d))
    parts = [get("context"), get("text")]
    parts += [f"({letter}) {choice}" for letter, choice in (get("choices", {}) or {}).items()]
    return IMAGE_MARKER.sub("[figure]", " ".join(p for p in parts if p)).strip()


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
            for section in sections:
                for ex in section.get("exercises", []):
                    topic = _number(course, ex.get("topic_checked", ""))
                    if not topic:
                        continue                       # not checked, or "Undefined"
                    text = exercise_text(ex)
                    if (text, topic) in seen:
                        continue                       # same exercise in another copy of the book
                    seen.add((text, topic))
                    books.add(path.stem)
                    examples.append(Example(path.name, section.get("title", ""), ex.get("part", ""),
                                            ex.get("number", 0), text, topic, _number(course, ex.get("topic", ""))))
        except (ValueError, TypeError, AttributeError):
            continue                                   # not an extractor result
    return examples, len(books)


class ExampleFinder:
    """Finds the checked examples most similar to an exercise (TF-IDF cosine similarity)."""

    def __init__(self, examples: list[Example], course: Course, count: int = DEFAULT_EXAMPLES):
        self.examples = examples
        self.course = course
        self.count = count
        documents = [_tokens(e.text) for e in examples]
        frequency = Counter(token for tokens in documents for token in set(tokens))
        total = len(documents)
        self._idf = {t: math.log((1 + total) / (1 + f)) + 1 for t, f in frequency.items()}
        self._vectors = [self._vector(tokens) for tokens in documents]

    def similar(self, text: str, exclude: tuple | None = None) -> list[Example]:
        """The `count` most similar examples. `exclude`: identity (book, section, part, number) of the
        exercise itself, so it never sees its own answer (used by --evaluate)."""
        if not self.examples or self.count <= 0:
            return []
        query = self._vector(_tokens(text))
        scored = [(_cosine(query, vector), i) for i, vector in enumerate(self._vectors)
                  if self.examples[i].identity() != exclude and self.examples[i].text != text]
        scored.sort(key=lambda pair: (-pair[0], pair[1]))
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
