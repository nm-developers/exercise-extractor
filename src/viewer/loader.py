"""Load the JSON files produced by the extractor (no Streamlit code here, so it is easy to test)."""

import json
import os
from pathlib import Path

# Subfolders that are not subjects (the extractor's automatic copy of every result).
SKIP_FOLDERS = {"raw_exercises"}

# Name used for books saved directly in the output folder (not in a subject subfolder).
MAIN_FOLDER = "(main folder)"

# Shown for exercises without a unit or topic (not categorized, or the categorizer found none).
UNCATEGORIZED = "Uncategorized"


def list_json_files(folder: Path) -> list[Path]:
    """All .json files directly in a folder, sorted by name."""
    if not folder.is_dir():
        return []
    return sorted(p for p in folder.iterdir() if p.is_file() and p.suffix.lower() == ".json")


def _skipped_folder(name: str, root: Path, parent: Path) -> bool:
    if name.startswith(".") or name.endswith("_images"):
        return True                                  # caches and image folders
    return name in SKIP_FOLDERS and root.name not in SKIP_FOLDERS


def find_books(root: Path) -> dict[str, list[Path]]:
    """All .json files in `root` and its subfolders, grouped by subject.

    The subject is the subfolder a file is in, e.g. exercises/AP Physics 1/book.json -> "AP Physics 1".
    Files directly in `root` go under MAIN_FOLDER. Subfolders named in SKIP_FOLDERS are ignored
    (so books are not listed twice), unless `root` itself is that folder, and so are hidden folders
    like ".categorizer_cache" (caches, not books).
    """
    if not root.is_dir():
        return {}
    books: dict[str, list[Path]] = {}
    # os.walk, skipping the folders that never hold books (image folders, caches, raw_exercises) before
    # entering them: they hold thousands of files, and listing them on every page refresh made the
    # viewer hang on a slow (synced) disk.
    for folder, subfolders, files in os.walk(root):
        relative_folder = Path(folder).relative_to(root)
        subfolders[:] = sorted(name for name in subfolders if not _skipped_folder(name, root, relative_folder))
        for name in sorted(files):
            if name.lower().endswith(".json"):
                subject = relative_folder.as_posix() if relative_folder.parts else MAIN_FOLDER
                books.setdefault(subject, []).append(Path(folder) / name)
    return dict(sorted(books.items(), key=lambda kv: (kv[0] == MAIN_FOLDER, kv[0].lower())))


def frq_items(exercise: dict) -> list[str]:
    """Items of a free-response question, ["a", "b", "c"...] ([] if not split into items; see extractor.items)."""
    from extractor.items import item_letters
    return item_letters(exercise)


def load_sections(json_path: Path) -> list[dict]:
    """Read one extractor JSON file: a list of sections, each with its exercises."""
    return json.loads(json_path.read_text(encoding="utf-8"))


def unit_of(exercise: dict) -> str:
    return exercise.get("unit") or UNCATEGORIZED


def topic_of(exercise: dict) -> str:
    return exercise.get("topic") or UNCATEGORIZED


def class_of(exercise: dict, section_title: str = "") -> str:
    """Practice Test Exercise / Topic Exercise: the class checked by hand, else the extractor's; older
    files without it get it from the section title."""
    from extractor.models import exercise_class_of
    return (exercise.get("exercise_class_checked") or exercise.get("exercise_class")
            or exercise_class_of(section_title))


def filter_exercises(exercises: list[dict], part: str | None = None, search: str = "",
                     unit: str | None = None, topic: str | None = None,
                     exercise_class: str | None = None, section_title: str = "") -> list[dict]:
    """Keep exercises of a given part, unit, topic and class, and/or containing a search term (case-insensitive)."""
    search = search.strip().lower()
    result = []
    for ex in exercises:
        if part and ex.get("part") != part:
            continue
        if unit and unit_of(ex) != unit:
            continue
        if topic and topic_of(ex) != topic:
            continue
        if exercise_class and class_of(ex, section_title) != exercise_class:
            continue
        if search:
            haystack = " ".join([ex.get("text", ""), ex.get("context", ""), *ex.get("choices", {}).values()]).lower()
            if search not in haystack:
                continue
        result.append(ex)
    return result
