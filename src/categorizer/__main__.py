"""Categorize already-extracted exercises: add "unit" and "topic" to each exercise of the JSON files.

Usage:
    python -m categorizer "exercises/AP Calculus AB"          # every .json in that folder
    python -m categorizer "exercises/AP Calculus AB/book.json"  # one file
    python -m categorizer <folder> --force                    # ask the model again (ignore the cache)
    python -m categorizer <folder> --model qwen3:4b           # use another Ollama model

The course (e.g. AP Calculus AB) is recognized from the folder name, or else from the book name.
The .txt file next to each .json is rewritten too. Needs Ollama running, with the model downloaded.
"""

import argparse
import json
import sys
from pathlib import Path

from categorizer.core import CACHE_FOLDER, CategorizerError, DEFAULT_MODEL, DEFAULT_REFERENCE, categorize_book
from extractor import exporter
from extractor.models import Exercise, Section


def load_sections(path: Path) -> list[Section]:
    sections = []
    for data in json.loads(path.read_text(encoding="utf-8")):
        exercises = [Exercise(**{k: v for k, v in ex.items() if k in Exercise.__dataclass_fields__})
                     for ex in data.get("exercises", [])]
        sections.append(Section(data["title"], data["start_page"], data["end_page"], exercises))
    return sections


def main() -> None:
    arg_parser = argparse.ArgumentParser(description="Add the AP unit and topic to each extracted exercise.")
    arg_parser.add_argument("input", type=Path, help="A folder of extractor .json files, or one .json file")
    arg_parser.add_argument("--model", default=DEFAULT_MODEL, help=f"Ollama model (default: {DEFAULT_MODEL})")
    arg_parser.add_argument("--reference", type=Path, default=DEFAULT_REFERENCE,
                            help=f"AP reference database (default: {DEFAULT_REFERENCE})")
    arg_parser.add_argument("--force", action="store_true", help="Ask the model again for every exercise")
    args = arg_parser.parse_args()

    if args.input.is_file():
        files = [args.input]
    elif args.input.is_dir():
        files = sorted(args.input.glob("*.json"))
    else:
        sys.exit(f"Not found: {args.input}")
    if not files:
        sys.exit(f"No .json files found in {args.input}")

    for path in files:
        print(f"\n📗 {path.name}")
        try:
            sections = load_sections(path)
        except (ValueError, KeyError, TypeError) as error:
            print(f"   ⚠ Not an extractor result ({type(error).__name__}) — skipped")
            continue
        try:
            summary = categorize_book(sections, [path.parent.name, path.stem],
                                      path.parent / CACHE_FOLDER / f"{path.stem}.json",
                                      model=args.model, reference=args.reference, force=args.force)
        except (CategorizerError, FileNotFoundError) as error:
            sys.exit(f"   ❌ Categorizer stopped: {error}")
        exporter.save_json(sections, path)
        exporter.save_txt(sections, path.with_suffix(".txt"))
        print(f"   {summary}")


if __name__ == "__main__":
    main()
