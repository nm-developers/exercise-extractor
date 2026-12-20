"""Decide the unit and topic of an exercise by asking a local Ollama model.

The model gets the course's official topic list, solved examples checked by hand (see examples.py)
and the exercise, and answers with a topic number ("2.1"). An answer that is not one of the official
topics is ignored (unit and topic stay empty). Answers are cached, so each exercise is only asked
once per model and set of examples.
"""

import hashlib
import json
import re
from pathlib import Path

from categorizer.reference import Course

DEFAULT_MODEL = "qwen3:8b"
MAX_EXPLANATION = 1200        # characters of the explanation sent to the model (it helps, but costs time)
TOPIC_NUMBER = re.compile(r"\b\d{1,2}\.\d{1,2}\b")
IMAGE_MARKER = re.compile(r"\[\[IMG:[^\]]*\]\]")


class CategorizerError(Exception):
    """Ollama can't be used (not running, model not downloaded...)."""


class Matcher:
    def __init__(self, course: Course, model: str = DEFAULT_MODEL, cache_file: Path | None = None,
                 client=None):
        self.course = course
        self.model = model
        self.cache_file = cache_file
        self.cache = json.loads(cache_file.read_text(encoding="utf-8")) if cache_file and cache_file.is_file() else {}
        self._client = client
        self._system = _system_prompt(course)

    def categorize(self, exercise, use_cache: bool = True, examples: str = "") -> tuple[str, str]:
        """(unit, topic) of the exercise, or ("", "") if the model's answer is not a valid topic.
        `examples`: solved examples to show before the exercise (ExampleFinder.prompt)."""
        question = _exercise_prompt(exercise)
        if examples:
            question = f"{examples}\n\nNow this exercise:\n{question}"
        key = hashlib.sha1(f"{self.model}|{self.course.course_id}|{question}".encode("utf-8")).hexdigest()
        if use_cache and key in self.cache:
            number = self.cache[key]
        else:
            number = self._ask(question)
            self.cache[key] = number
        topic = self.course.topics.get(number)
        return (topic.unit, topic.label) if topic else ("", "")

    def save_cache(self) -> None:
        if self.cache_file:
            self.cache_file.parent.mkdir(parents=True, exist_ok=True)
            self.cache_file.write_text(json.dumps(self.cache, indent=1), encoding="utf-8")

    def _ask(self, question: str) -> str:
        client = self._client or self._connect()
        try:
            response = client.chat(
                model=self.model,
                messages=[{"role": "system", "content": self._system}, {"role": "user", "content": question}],
                think=False,                                   # answer directly, no long reasoning
                # Same answer every time; room for the topic list, the examples and the exercise.
                options={"temperature": 0, "num_ctx": _context_size(self._system, question)},
            )
        except Exception as error:
            raise CategorizerError(_explain(error, self.model)) from error
        answer = response.message.content or ""
        for number in TOPIC_NUMBER.findall(answer):
            if number in self.course.topics:
                return number
        return ""

    def _connect(self):
        try:
            import ollama
        except ImportError as error:
            raise CategorizerError('The "ollama" package is not installed. Run: pip install -e ".[categorizer]"') from error
        self._client = ollama.Client()
        return self._client


def _context_size(*texts: str) -> int:
    """Tokens the model must read: 8192, or more when there are many examples (about 3 characters
    per token, plus room for the answer), rounded up to a multiple of 4096."""
    needed = sum(len(t) for t in texts) // 3 + 512
    return max(8192, -(-needed // 4096) * 4096)


def _system_prompt(course: Course) -> str:
    lines = [f"You categorize {course.name} exercises by the official course topics.",
             "Reply with ONLY the number of the single best-matching topic (for example: 2.1). No other text.",
             "", "Topics:"]
    unit = None
    for topic in course.topics.values():
        if topic.unit != unit:
            unit = topic.unit
            lines.append(unit)
        lines.append(f"  {topic.number} {topic.name}")
    return "\n".join(lines)


def _exercise_prompt(exercise) -> str:
    parts = [f"Exercise: {exercise.text}"]
    if exercise.context:
        parts.insert(0, f"Context: {exercise.context}")
    for letter, choice in exercise.choices.items():
        parts.append(f"({letter}) {choice}")
    if exercise.explanation:
        parts.append(f"Solution: {exercise.explanation[:MAX_EXPLANATION]}")
    parts.append("Topic number:")
    return IMAGE_MARKER.sub("[figure]", "\n".join(parts))


def _explain(error: Exception, model: str) -> str:
    text = str(error)
    if "not found" in text.lower() or getattr(error, "status_code", None) == 404:
        return f'the model "{model}" is not downloaded. Run: ollama pull {model}'
    if isinstance(error, ConnectionError) or "connect" in text.lower():
        return "can't reach Ollama. Is it running? (Start the Ollama app, then try again.)"
    return f"{type(error).__name__}: {text}"
