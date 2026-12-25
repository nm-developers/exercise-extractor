"""Categorize already-extracted exercises: add "unit" and "topic" to each exercise of the JSON files.

Usage:
    python -m categorizer "exercises/AP Calculus AB"          # every .json in that folder
    python -m categorizer "exercises/AP Calculus AB/book.json"  # one file
    python -m categorizer <folder> --force                    # ask the model again (ignore the cache)
    python -m categorizer <folder> --model qwen3:4b           # use another Ollama model
    python -m categorizer <folder> --examples 12              # show 12 checked examples per exercise (default 8)
    python -m categorizer <folder> --min-similarity 0.3       # only examples at least 0.3 similar (default 0.2)
    python -m categorizer <folder> --evaluate                 # accuracy on the exercises checked by hand

The course (e.g. AP Calculus AB) is recognized from the folder name, or else from the book name.
Exercises checked by hand in the viewer (in any .json under the folder) are shown to the model as
solved examples; exercises already checked are not asked again (they keep the model's first answer).
Figures are described in the prompt when "<book>_images/<image>.txt" exists (python -m categorizer.describe).
The .txt file next to each .json is rewritten too. Needs Ollama running, with the model downloaded.
"""

import argparse
import sys
from pathlib import Path

from categorizer.core import (CACHE_FOLDER, CategorizerError, DEFAULT_EXAMPLES, DEFAULT_MODEL, DEFAULT_REFERENCE,
                             MIN_SIMILARITY, categorize_book, evaluate_book)
from categorizer.figures import images_folder
from extractor import exporter
from extractor.exporter import load_sections


def main() -> None:
    arg_parser = argparse.ArgumentParser(description="Add the AP unit and topic to each extracted exercise.")
    arg_parser.add_argument("input", type=Path, help="A folder of extractor .json files, or one .json file")
    arg_parser.add_argument("--model", default=DEFAULT_MODEL, help=f"Ollama model (default: {DEFAULT_MODEL})")
    arg_parser.add_argument("--reference", type=Path, default=DEFAULT_REFERENCE,
                            help=f"AP reference database (default: {DEFAULT_REFERENCE})")
    arg_parser.add_argument("--force", action="store_true", help="Ask the model again for every exercise")
    arg_parser.add_argument("--examples", type=int, default=DEFAULT_EXAMPLES, metavar="N",
                            help=f"Checked exercises shown to the model as examples for each exercise "
                                 f"(default: {DEFAULT_EXAMPLES}; 0 = none)")
    arg_parser.add_argument("--min-similarity", type=float, default=MIN_SIMILARITY, metavar="S",
                            help=f"Only show examples at least this similar to the exercise (word-match score "
                                 f"from 0 to 1; default: {MIN_SIMILARITY}). None similar enough: no examples")
    arg_parser.add_argument("--evaluate", action="store_true",
                            help="Don't change anything: ask the model about the exercises checked by hand "
                                 "(without showing each one its own answer) and print the accuracy")
    args = arg_parser.parse_args()

    if args.input.is_file():
        files, examples_folder = [args.input], args.input.parent
    elif args.input.is_dir():
        files, examples_folder = sorted(args.input.glob("*.json")), args.input
    else:
        sys.exit(f"Not found: {args.input}")
    if not files:
        sys.exit(f"No .json files found in {args.input}")

    totals = [0, 0, 0]
    for path in files:
        print(f"\n📗 {path.name}")
        try:
            sections = load_sections(path)
        except (ValueError, KeyError, TypeError) as error:
            print(f"   ⚠ Not an extractor result ({type(error).__name__}) — skipped")
            continue
        cache_file = path.parent / CACHE_FOLDER / f"{path.stem}.json"
        try:
            if args.evaluate:
                result = evaluate_book(sections, [path.parent.name, path.stem], path.name, cache_file,
                                       model=args.model, reference=args.reference,
                                       examples_folder=examples_folder, example_count=args.examples,
                                       min_similarity=args.min_similarity, images_folder=images_folder(path))
                for i, value in enumerate(result):
                    totals[i] += value
                print("   " + _accuracy(*result))
                continue
            summary = categorize_book(sections, [path.parent.name, path.stem], cache_file,
                                      model=args.model, reference=args.reference, force=args.force,
                                      examples_folder=examples_folder, example_count=args.examples,
                                      min_similarity=args.min_similarity, images_folder=images_folder(path))
        except (CategorizerError, FileNotFoundError) as error:
            sys.exit(f"   ❌ Categorizer stopped: {error}")
        exporter.save_json(sections, path)
        exporter.save_txt(sections, path.with_suffix(".txt"))
        print(f"   {summary}")
    if args.evaluate and len(files) > 1:
        print(f"\n🧪 All books: {_accuracy(*totals)}")


def _accuracy(total: int, unit_ok: int, topic_ok: int) -> str:
    if not total:
        return "🧪 No exercises checked by hand — nothing to evaluate"
    return (f"🧪 {total} checked exercises / items: unit {unit_ok}/{total} ({unit_ok / total:.0%}), "
            f"topic {topic_ok}/{total} ({topic_ok / total:.0%})")


if __name__ == "__main__":
    main()
