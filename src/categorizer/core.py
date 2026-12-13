"""Categorize the exercises of one book (used by the categorizer command and by the extractor)."""

import time
from pathlib import Path

from categorizer.examples import DEFAULT_EXAMPLES, ExampleFinder, collect, exercise_text
from categorizer.matcher import DEFAULT_MODEL, CategorizerError, Matcher
from categorizer.reference import DEFAULT_REFERENCE, find_course, load_courses

CACHE_FOLDER = ".categorizer_cache"
_courses_cache: dict = {}


def _course(names: list[str], reference: Path):
    key = str(reference.resolve())
    if key not in _courses_cache:
        _courses_cache[key] = load_courses(reference)
    courses = _courses_cache[key]
    return find_course(courses, *names), courses


def _finder(course, courses, examples_folder: Path | None, count: int) -> ExampleFinder | None:
    """Checked exercises of this course in the output folder, as examples for the model. Prints how many."""
    if not examples_folder or count <= 0:
        return None
    examples, books = collect(examples_folder, course, courses)
    used = min(count, len(examples))
    print(f"   🏷 Examples: {len(examples)} checked exercises found ({books} book{'s' if books != 1 else ''}); "
          f"{used} used per exercise")
    return ExampleFinder(examples, course, count) if examples else None


def categorize_book(sections, names: list[str], cache_file: Path, model: str = DEFAULT_MODEL,
                    reference: Path = DEFAULT_REFERENCE, force: bool = False,
                    examples_folder: Path | None = None, example_count: int = DEFAULT_EXAMPLES) -> str:
    """Fill in ex.unit and ex.topic for every exercise not yet checked by hand (checked exercises keep
    the model's first answer). `names`: where the course is looked for (subject folder, book name).
    `examples_folder`: where to look for checked exercises to show the model as examples.
    Returns a one-line summary. Raises CategorizerError if Ollama can't be used, and
    FileNotFoundError if the reference database is missing."""
    course, courses = _course(names, reference)
    exercises = [ex for s in sections for ex in s.exercises]
    if course is None:
        for ex in exercises:
            ex.unit, ex.topic = "", ""
        return "⚠ Course not recognized from the folder or book name — unit and topic left empty"

    finder = _finder(course, courses, examples_folder, example_count)
    matcher = Matcher(course, model, cache_file)
    found = skipped = 0
    start = time.time()
    try:
        for i, ex in enumerate(exercises, 1):
            if ex.unit_checked and ex.topic_checked:
                skipped += 1                       # already checked by hand: nothing to predict
            else:
                shown = finder.prompt(finder.similar(exercise_text(ex))) if finder else ""
                ex.unit, ex.topic = matcher.categorize(ex, use_cache=not force, examples=shown)
            found += bool(ex.topic)
            print(f"   🏷 {course.name}: {i}/{len(exercises)}", end="\r", flush=True)
    finally:
        matcher.save_cache()                       # keep what was done, even if interrupted
        print(" " * 60, end="\r")
    return (f"🏷 {found} of {len(exercises)} exercises categorized ({course.name}, {model}, "
            f"{time.time() - start:.0f} s; {skipped} already checked, not asked again)")


def evaluate_book(sections, names: list[str], book_file: str, cache_file: Path, model: str = DEFAULT_MODEL,
                  reference: Path = DEFAULT_REFERENCE, examples_folder: Path | None = None,
                  example_count: int = DEFAULT_EXAMPLES) -> tuple[int, int, int]:
    """Ask the model again about every exercise checked by hand, WITHOUT showing it its own answer
    as an example, and compare with the checked unit and topic. Nothing is changed.
    Returns (exercises evaluated, unit right, topic right)."""
    course, courses = _course(names, reference)
    if course is None:
        return 0, 0, 0
    finder = _finder(course, courses, examples_folder, example_count)
    matcher = Matcher(course, model, cache_file)
    total = unit_ok = topic_ok = 0
    try:
        for section in sections:
            for ex in section.exercises:
                topic_number = ex.topic_checked.split(" ", 1)[0] if ex.topic_checked else ""
                if not (ex.unit_checked and topic_number in course.topics):
                    continue                           # not checked, or "Undefined"
                own = (book_file, section.title, ex.part, ex.number)
                shown = finder.prompt(finder.similar(exercise_text(ex), exclude=own)) if finder else ""
                unit, topic = matcher.categorize(ex, examples=shown)
                total += 1
                unit_ok += unit == ex.unit_checked
                topic_ok += topic == ex.topic_checked
                print(f"   🧪 {course.name}: {total}", end="\r", flush=True)
    finally:
        matcher.save_cache()
        print(" " * 60, end="\r")
    return total, unit_ok, topic_ok


__all__ = ["categorize_book", "evaluate_book", "CategorizerError", "CACHE_FOLDER", "DEFAULT_MODEL",
           "DEFAULT_REFERENCE", "DEFAULT_EXAMPLES"]
