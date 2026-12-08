"""Step 5: save the extracted exercises."""

import json
from dataclasses import asdict
from pathlib import Path

from extractor.models import Section


def save_json(sections: list[Section], path: Path) -> None:
    data = [asdict(s) for s in sections]
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def save_images(sections: list[Section], images: dict[str, bytes], out_dir: Path, name: str) -> None:
    """Save the images used by the exercises as PNG files in "<out_dir>/<name>_images/"."""
    used = {image_id for s in sections for ex in s.exercises for image_id in ex.images + ex.explanation_images}
    if not used:
        return
    folder = out_dir / f"{name}_images"
    folder.mkdir(parents=True, exist_ok=True)
    for image_id in used:
        (folder / f"{image_id}.png").write_bytes(images[image_id])


def image_paths(sections: list[Section], name: str) -> None:
    """Turn image ids ("p27_1") into paths relative to the .json ("<name>_images/p27_1.png")."""
    for s in sections:
        for ex in s.exercises:
            ex.images = [f"{name}_images/{image_id}.png" for image_id in ex.images]
            ex.explanation_images = [f"{name}_images/{image_id}.png" for image_id in ex.explanation_images]


def save_txt(sections: list[Section], path: Path) -> None:
    lines: list[str] = []
    for section in sections:
        lines.append(f"{'=' * 70}\n{section.title}  (pages {section.start_page}–{section.end_page})\n{'=' * 70}")
        part = None
        for ex in section.exercises:
            if ex.part and ex.part != part:
                part = ex.part
                lines.append(f"\n--- {part} ---")
            if ex.context:
                lines.append(f"\n[Context] {ex.context}")
            lines.append(f"\n{ex.number}. {ex.text}   (p. {ex.page})")
            if ex.unit or ex.topic:
                lines.append(f"   [{ex.unit} | {ex.topic}]")
            for image in ex.images:
                lines.append(f"   [image: {image}]")
            for letter, choice in ex.choices.items():
                lines.append(f"   ({letter}) {choice}")
            if ex.answer:
                lines.append(f"   ✔ Answer: ({ex.answer})")
            if ex.explanation:
                lines.append(f"   Explanation: {ex.explanation}")
            for image in ex.explanation_images:
                lines.append(f"   [explanation image: {image}]")
        lines.append("")
    path.write_text("\n".join(lines), encoding="utf-8")
