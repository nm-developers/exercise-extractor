"""Write a short text description of each exercise figure, with a local Ollama vision model.

Usage:
    python -m categorizer.describe "exercises/AP Calculus AB"            # every .json in that folder
    python -m categorizer.describe "exercises/AP Calculus AB/book.json"  # one book
    python -m categorizer.describe <folder> --model gemma3:12b           # another vision model

For each image used by the exercises (statement and explanation), a .txt file with the same name is
written next to it ("book_images/p33_5.png" -> "book_images/p33_5.txt"). Images that already have a
description are skipped, so descriptions fixed by hand are never overwritten (delete a .txt to have it
written again). The JSON files are not changed. The categorizer then uses the descriptions in its
prompts (see figures.py). Needs Ollama running, with the model downloaded (ollama pull <model>).
"""

import argparse
import json
import sys
import time
from pathlib import Path

from categorizer.figures import images_folder
from categorizer.matcher import CategorizerError, _explain

DEFAULT_VISION_MODEL = "qwen2.5vl:7b"
PROMPT = ("This figure belongs to a {subject} exercise. Describe it in one to three short sentences for "
          "someone who can't see it, so they can tell which calculus topic the exercise is about: the kind "
          "of figure (graph, table, region, diagram...), what it shows (curves, axes, labels, shaded regions, "
          "key points and values). Plain text only. Don't solve anything.")


def used_images(json_path: Path) -> list[str]:
    """Image ids ("p33_5") used by the exercises of one book, in order, each once."""
    sections = json.loads(json_path.read_text(encoding="utf-8"))
    ids = []
    for section in sections:
        for ex in section.get("exercises", []):
            for image in ex.get("images", []) + ex.get("explanation_images", []):
                image_id = Path(image).stem
                if image_id not in ids:
                    ids.append(image_id)
    return ids


def describe(client, model: str, image: Path, subject: str) -> str:
    try:
        response = client.chat(model=model, messages=[{"role": "user", "content": PROMPT.format(subject=subject),
                                                       "images": [str(image)]}],
                               options={"temperature": 0, "num_predict": 200})
    except Exception as error:
        raise CategorizerError(_explain(error, model)) from error
    return " ".join((response.message.content or "").split())


def main() -> None:
    arg_parser = argparse.ArgumentParser(description="Write a text description of each exercise figure.")
    arg_parser.add_argument("input", type=Path, help="A folder of extractor .json files, or one .json file")
    arg_parser.add_argument("--model", default=DEFAULT_VISION_MODEL,
                            help=f"Ollama vision model (default: {DEFAULT_VISION_MODEL})")
    args = arg_parser.parse_args()

    files = [args.input] if args.input.is_file() else sorted(args.input.glob("*.json")) if args.input.is_dir() else []
    if not files:
        sys.exit(f"No .json files found: {args.input}")
    try:
        import ollama
    except ImportError:
        sys.exit('The "ollama" package is not installed. Run: pip install -e ".[categorizer]"')
    client = ollama.Client()

    for path in files:
        print(f"\n📗 {path.name}")
        try:
            ids = used_images(path)
        except (ValueError, TypeError, AttributeError):
            print("   ⚠ Not an extractor result — skipped")
            continue
        folder = images_folder(path)
        todo = [i for i in ids if (folder / f"{i}.png").is_file() and not (folder / f"{i}.txt").is_file()]
        print(f"   🖼 {len(ids)} images, {len(ids) - len(todo)} already described, {len(todo)} to describe")
        start = time.time()
        for k, image_id in enumerate(todo, 1):
            try:
                text = describe(client, args.model, folder / f"{image_id}.png", path.parent.name)
            except CategorizerError as error:
                sys.exit(f"   ❌ Stopped: {error}")
            if text:
                (folder / f"{image_id}.txt").write_text(text + "\n", encoding="utf-8")
            print(f"   🖼 {k}/{len(todo)}", end="\r", flush=True)
        if todo:
            print(f"   ✅ {len(todo)} described ({args.model}, {time.time() - start:.0f} s)")


if __name__ == "__main__":
    main()
