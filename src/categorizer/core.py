"""Categorize the exercises of one book (used by the categorizer command and by the extractor)."""

import time
from pathlib import Path
from types import SimpleNamespace

from categorizer.examples import (DEFAULT_EXAMPLES, MIN_SIMILARITY, ExampleFinder, collect, exercise_text,
                                  item_example_text)
from extractor.items import checked_version, item_letters, item_text, split_explanation, split_question
from categorizer.figures import with_figures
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


def _finder(course, courses, examples_folder: Path | None, count: int,
            min_similarity: float = MIN_SIMILARITY) -> ExampleFinder | None:
    """Checked exercises (and free-response items) of this course in the output folder, as examples for the
    model. Prints how many."""
    if not examples_folder or count <= 0:
        return None
    examples, books = collect(examples_folder, course, courses)
    items = sum(1 for e in examples if e.item)
    print(f"   🏷 Examples: {len(examples)} checked ({len(examples) - items} exercises, {items} free-response items; "
          f"{books} book{'s' if books != 1 else ''}); up to {count} per question, if at least "
          f"{min_similarity:.2f} similar")
    return ExampleFinder(examples, course, count, min_similarity) if examples else None


def _examples(finder: ExampleFinder | None, text: str, exclude: tuple | None = None) -> str:
    return finder.prompt(finder.similar(text, exclude=exclude)) if finder else ""


def _item(ex, letter: str, stem: str, items: dict, explanations: dict, folder: Path | None = None):
    """One item of a free-response question as an exercise for the model: introduction + item, and the
    item's part of the solution."""
    return _described(SimpleNamespace(text=item_text(stem, items[letter]), context=checked_version(ex).context,
                                      choices={}, explanation=explanations.get(letter, "")), folder)


def _described(question, folder: Path | None):
    """The question with each image marker as "[figure: <description>]" (figures.py)."""
    return SimpleNamespace(context=with_figures(question.context, folder), text=with_figures(question.text, folder),
                           choices={k: with_figures(v, folder) for k, v in question.choices.items()},
                           explanation=with_figures(question.explanation, folder))


def _no_examples_note(finder: ExampleFinder | None) -> str:
    return f"; {finder.without} of {finder.asked} with no similar example" if finder else ""


def categorize_book(sections, names: list[str], cache_file: Path, model: str = DEFAULT_MODEL,
                    reference: Path = DEFAULT_REFERENCE, force: bool = False,
                    examples_folder: Path | None = None, example_count: int = DEFAULT_EXAMPLES,
                    min_similarity: float = MIN_SIMILARITY, images_folder: Path | None = None) -> str:
    """Fill in ex.unit and ex.topic for every exercise not yet checked by hand (checked exercises keep
    the model's first answer). The model reads each exercise as checked by hand: the corrected statement
    and explanation when they exist (extractor.items.checked_version). Free-response questions split into
    items (a), (b)... also get a unit and
    topic per item, in ex.items (items checked by hand are not asked again). `names`: where the course is looked for (subject folder, book name).
    `examples_folder`: where to look for checked exercises to show the model as examples.
    `images_folder`: the book's images, with their text descriptions (figures.py), if any.
    Returns a one-line summary. Raises CategorizerError if Ollama can't be used, and
    FileNotFoundError if the reference database is missing."""
    course, courses = _course(names, reference)
    exercises = [ex for s in sections for ex in s.exercises]
    if course is None:
        for ex in exercises:
            ex.unit, ex.topic = "", ""
        return "⚠ Course not recognized from the folder or book name — unit and topic left empty"

    finder = _finder(course, courses, examples_folder, example_count, min_similarity)
    matcher = Matcher(course, model, cache_file)
    found = skipped = item_count = items_found = items_skipped = 0
    start = time.time()
    try:
        for i, ex in enumerate(exercises, 1):
            if ex.unit_checked and ex.topic_checked:
                skipped += 1                       # already checked by hand: nothing to predict
            else:
                ex.unit, ex.topic = matcher.categorize(_described(checked_version(ex), images_folder),
                                                       use_cache=not force,                # corrected text
                                                       examples=_examples(finder, exercise_text(ex, images_folder)))
            found += bool(ex.topic)
            letters = item_letters(ex)
            if letters:                            # free response: also each item on its own
                stem, items = split_question(ex)
                explanations = split_explanation(ex, letters)
                predictions = dict(ex.items or {})
                for letter in letters:
                    item_count += 1
                    if ((ex.items_checked or {}).get(letter) or {}).get("topic_checked") and letter in predictions:
                        items_skipped += 1         # checked by hand: keep the model's first answer
                    else:
                        unit, topic = matcher.categorize(_item(ex, letter, stem, items, explanations,
                                                               images_folder), use_cache=not force,
                                                         examples=_examples(finder, item_example_text(
                                                             ex, letter, images_folder)))
                        predictions[letter] = {"unit": unit, "topic": topic}
                    items_found += bool(predictions[letter].get("topic"))
                ex.items = {letter: predictions[letter] for letter in letters}
            else:
                ex.items = {}
            print(f"   🏷 {course.name}: {i}/{len(exercises)}", end="\r", flush=True)
    finally:
        matcher.save_cache()                       # keep what was done, even if interrupted
        print(" " * 60, end="\r")
    items_note = (f"; {items_found} of {item_count} free-response items ({items_skipped} already checked)"
                  if item_count else "")
    return (f"🏷 {found} of {len(exercises)} exercises categorized ({course.name}, {model}, "
            f"{time.time() - start:.0f} s; {skipped} already checked, not asked again{items_note}"
            f"{_no_examples_note(finder)})")


def evaluate_book(sections, names: list[str], book_file: str, cache_file: Path, model: str = DEFAULT_MODEL,
                  reference: Path = DEFAULT_REFERENCE, examples_folder: Path | None = None,
                  example_count: int = DEFAULT_EXAMPLES, min_similarity: float = MIN_SIMILARITY,
                  images_folder: Path | None = None) -> tuple[int, int, int]:
    """Ask the model again about every exercise (and free-response item) checked by hand, WITHOUT showing
    it its own answer as an example, and compare with the checked unit and topic. Nothing is changed.
    Returns (exercises and items evaluated, unit right, topic right)."""
    course, courses = _course(names, reference)
    if course is None:
        return 0, 0, 0
    finder = _finder(course, courses, examples_folder, example_count, min_similarity)
    matcher = Matcher(course, model, cache_file)
    total = unit_ok = topic_ok = 0
    is_topic = lambda label: bool(label) and label.split(" ", 1)[0] in course.topics   # not "Undefined"
    try:
        for section in sections:
            for ex in section.exercises:
                letters = item_letters(ex)
                if letters:                            # free response: each checked item
                    stem, items = split_question(ex)
                    explanations = split_explanation(ex, letters)
                    questions = []
                    for letter in letters:
                        checked = (ex.items_checked or {}).get(letter) or {}
                        if is_topic(checked.get("topic_checked", "")):
                            questions.append((_item(ex, letter, stem, items, explanations, images_folder),
                                              item_example_text(ex, letter, images_folder), letter,
                                              checked.get("unit_checked", ""), checked["topic_checked"]))
                elif ex.unit_checked and is_topic(ex.topic_checked):
                    questions = [(_described(checked_version(ex), images_folder), exercise_text(ex, images_folder),
                                  "", ex.unit_checked, ex.topic_checked)]
                else:
                    continue                           # not checked, or "Undefined"
                for question, text, letter, unit_checked, topic_checked in questions:
                    own = (book_file, section.title, ex.part, ex.number, letter)
                    unit, topic = matcher.categorize(question, examples=_examples(finder, text, exclude=own))
                    total += 1
                    unit_ok += unit == unit_checked
                    topic_ok += topic == topic_checked
                    print(f"   🧪 {course.name}: {total}", end="\r", flush=True)
    finally:
        matcher.save_cache()
        print(" " * 60, end="\r")
    if finder and finder.asked:
        print(f"   🏷 {finder.without} of {finder.asked} questions had no similar example (asked without examples)")
    return total, unit_ok, topic_ok


__all__ = ["categorize_book", "evaluate_book", "CategorizerError", "CACHE_FOLDER", "DEFAULT_MODEL",
           "DEFAULT_REFERENCE", "DEFAULT_EXAMPLES", "MIN_SIMILARITY"]
