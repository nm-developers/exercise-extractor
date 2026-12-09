"""Categorize the exercises of one book (used by the categorizer command and by the extractor)."""

import time
from pathlib import Path

from categorizer.matcher import DEFAULT_MODEL, CategorizerError, Matcher
from categorizer.reference import DEFAULT_REFERENCE, find_course, load_courses

CACHE_FOLDER = ".categorizer_cache"
_courses_cache: dict = {}


def categorize_book(sections, names: list[str], cache_file: Path, model: str = DEFAULT_MODEL,
                    reference: Path = DEFAULT_REFERENCE, force: bool = False) -> str:
    """Fill in ex.unit and ex.topic for every exercise. `names`: where the course is looked for
    (subject folder, book name). Returns a one-line summary. Raises CategorizerError if Ollama
    can't be used, and FileNotFoundError if the reference database is missing."""
    key = str(reference.resolve())
    if key not in _courses_cache:
        _courses_cache[key] = load_courses(reference)
    course = find_course(_courses_cache[key], *names)
    exercises = [ex for s in sections for ex in s.exercises]
    if course is None:
        for ex in exercises:
            ex.unit, ex.topic = "", ""
        return "⚠ Course not recognized from the folder or book name — unit and topic left empty"

    matcher = Matcher(course, model, cache_file)
    found, start = 0, time.time()
    try:
        for i, ex in enumerate(exercises, 1):
            ex.unit, ex.topic = matcher.categorize(ex, use_cache=not force)
            found += bool(ex.topic)
            print(f"   🏷 {course.name}: {i}/{len(exercises)}", end="\r", flush=True)
    finally:
        matcher.save_cache()                       # keep what was done, even if interrupted
        print(" " * 60, end="\r")
    return (f"🏷 {found} of {len(exercises)} exercises categorized ({course.name}, {model}, "
            f"{time.time() - start:.0f} s)")


__all__ = ["categorize_book", "CategorizerError", "CACHE_FOLDER", "DEFAULT_MODEL", "DEFAULT_REFERENCE"]
