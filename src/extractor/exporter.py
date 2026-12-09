"""Step 5: save the extracted exercises."""

import json
from dataclasses import asdict
from pathlib import Path

from extractor.models import Exercise, Section


CHECKED_FIELDS = ("unit_checked", "topic_checked")


def save_json(sections: list[Section], path: Path) -> None:
    """Write the results. If the file already exists, the unit and topic checked by hand in the viewer
    are kept: they are copied into the new results (matched by section, part and exercise number),
    so re-running the extractor or the categorizer never loses them. (Save the .json before the .txt,
    so the .txt shows them too.)"""
    _keep_checked(sections, path)
    data = [asdict(s) for s in sections]
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def load_sections(path: Path) -> list[Section]:
    """Read a results .json back into Sections (unknown keys are ignored)."""
    sections = []
    for data in json.loads(path.read_text(encoding="utf-8")):
        exercises = [Exercise(**{k: v for k, v in ex.items() if k in Exercise.__dataclass_fields__})
                     for ex in data.get("exercises", [])]
        sections.append(Section(data["title"], data["start_page"], data["end_page"], exercises))
    return sections


def _keep_checked(sections: list[Section], path: Path) -> None:
    if not path.is_file():
        return
    try:
        checked = {}
        for section in json.loads(path.read_text(encoding="utf-8")):
            for ex in section.get("exercises", []):
                if any(ex.get(f) for f in CHECKED_FIELDS):
                    checked.setdefault((section.get("title"), ex.get("part"), ex.get("number")), ex)
    except (ValueError, TypeError, AttributeError):
        return                                       # not a readable results file: nothing to keep
    for section in sections:
        for ex in section.exercises:
            previous = checked.get((section.title, ex.part, ex.number))
            if previous:
                for field in CHECKED_FIELDS:
                    if not getattr(ex, field):
                        setattr(ex, field, previous.get(field, ""))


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
            if ex.unit_checked or ex.topic_checked:
                lines.append(f"   [checked: {ex.unit_checked} | {ex.topic_checked}]")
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
