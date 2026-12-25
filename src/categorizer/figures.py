"""Short text descriptions of the exercise figures, for the categorizer (the text model can't see images).

Each description is a text file next to its image, with the same name: "<book>_images/p33_5.png" ->
"<book>_images/p33_5.txt". The JSON is never changed. When the categorizer builds a prompt, the image
marker [[IMG:p33_5]] becomes "[figure: <description>]", or "[figure]" if there is no description.

The descriptions are written by `python -m categorizer.describe` (a local Ollama vision model), only for
images that have none, so a description fixed by hand is never overwritten.
"""

import re
from pathlib import Path

IMAGE_MARKER = re.compile(r"\[\[IMG:([^\]]*)\]\]")


def images_folder(json_path: Path) -> Path:
    """"exercises/AP Calculus AB/book.json" -> "exercises/AP Calculus AB/book_images"."""
    return json_path.with_name(f"{json_path.stem}_images")


def description(folder: Path | None, image_id: str) -> str:
    """The description of one image ("" if there is none), on one line."""
    file = folder / f"{image_id}.txt" if folder else None
    if not file or not file.is_file():
        return ""
    return " ".join(file.read_text(encoding="utf-8", errors="replace").split())


def with_figures(text: str, folder: Path | None) -> str:
    """Every image marker as "[figure: <description>]" ("[figure]" when there is no description)."""
    def figure(match: re.Match) -> str:
        found = description(folder, match.group(1))
        return f"[figure: {found}]" if found else "[figure]"
    return IMAGE_MARKER.sub(figure, text or "")
