"""Load the JSON files produced by the extractor (no Streamlit code here, so it is easy to test)."""

import json
from pathlib import Path


def list_json_files(folder: Path) -> list[Path]:
    """All .json files in the output folder, sorted by name."""
    if not folder.is_dir():
        return []
    return sorted(p for p in folder.iterdir() if p.is_file() and p.suffix.lower() == ".json")


def load_sections(json_path: Path) -> list[dict]:
    """Read one extractor JSON file: a list of sections, each with its exercises."""
    return json.loads(json_path.read_text(encoding="utf-8"))


def filter_exercises(exercises: list[dict], part: str | None = None, search: str = "") -> list[dict]:
    """Keep exercises of a given part and/or containing a search term (case-insensitive)."""
    search = search.strip().lower()
    result = []
    for ex in exercises:
        if part and ex.get("part") != part:
            continue
        if search:
            haystack = " ".join([ex.get("text", ""), ex.get("context", ""), *ex.get("choices", {}).values()]).lower()
            if search not in haystack:
                continue
        result.append(ex)
    return result
