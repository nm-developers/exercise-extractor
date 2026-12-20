"""Step 5: save the extracted exercises."""

import json
from dataclasses import asdict
from pathlib import Path

from extractor.ids import exercise_ids
from extractor.models import Exercise, Section, exercise_class_of


# Everything set by hand in the viewer (--edit): kept when the extractor or the categorizer rewrites the file.
CHECKED_FIELDS = ("unit_checked", "topic_checked", "exercise_class_checked",
                  "statement_check", "statement_fixed", "answer_check", "answer_fixed",
                  "explanation_check", "explanation_fixed", "figures_check", "defect", "severity", "category_exception",
                  "review_notes", "items_checked")


def save_json(sections: list[Section], path: Path) -> None:
    """Write the results. If the file already exists, everything set by hand in the viewer (CHECKED_FIELDS:
    checked unit, topic and class, statement and answer checks and corrections) is kept: copied into the
    new results (matched by section, part and exercise number), so re-running the extractor or the
    categorizer never loses it. Each exercise also gets its class (Practice Test / Topic Exercise) from
    its section title, and its ID ("TPR22-01-IA05", see ids.py). (Save the .json before the .txt, so the
    .txt shows them too.)"""
    _keep_checked(sections, path)
    for section, ids in zip(sections, exercise_ids(path.stem, sections)):
        for ex, exercise_id in zip(section.exercises, ids):
            ex.exercise_class = ex.exercise_class or exercise_class_of(section.title)  # Practice Test / Topic
            ex.exercise_id = exercise_id                                              # "TPR22-01-IA05"
            ex.choices = dict(sorted(ex.choices.items()))   # (A), (B), (C), (D), even if read column by column
    data = [asdict(s) for s in sections]
    for section in data:                             # the ID first in each exercise, for easy reading
        section["exercises"] = [{"exercise_id": e.pop("exercise_id"), **e} for e in section["exercises"]]
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def load_sections(path: Path) -> list[Section]:
    """Read a results .json back into Sections (unknown keys are ignored)."""
    sections = []
    for data in json.loads(path.read_text(encoding="utf-8")):
        exercises = [Exercise(**{k: v for k, v in ex.items() if k in Exercise.__dataclass_fields__})
                     for ex in data.get("exercises", [])]
        sections.append(Section(data["title"], data["start_page"], data["end_page"], exercises))
    return sections


def restore_checked(sections: list[Section], path: Path) -> None:
    """Before categorizing a new extraction: copy the hand checks from the existing .json and, for
    checked exercises, the model's first unit and topic too (they are not asked again)."""
    _keep_checked(sections, path, with_prediction=True)


def _keep_checked(sections: list[Section], path: Path, with_prediction: bool = False) -> None:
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
                if with_prediction and ex.unit_checked and ex.topic_checked:
                    ex.unit, ex.topic = previous.get("unit", ""), previous.get("topic", "")
                if with_prediction:              # items checked by hand keep the model's first answer too
                    for letter, item in (ex.items_checked or {}).items():
                        old = (previous.get("items") or {}).get(letter)
                        if item.get("topic_checked") and old:
                            ex.items[letter] = old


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
            lines.append(f"\n{ex.number}. {ex.text}   (p. {ex.page}" + (f", {ex.exercise_id})" if ex.exercise_id else ")"))
            if ex.unit or ex.topic:
                lines.append(f"   [{ex.unit} | {ex.topic}]")
            if ex.unit_checked or ex.topic_checked:
                lines.append(f"   [checked: {ex.unit_checked} | {ex.topic_checked}]")
            for letter, item in (ex.items or {}).items():
                lines.append(f"   ({letter}) [{item.get('unit', '')} | {item.get('topic', '')}]")
            for letter, item in (ex.items_checked or {}).items():
                lines.append(f"   ({letter}) [checked: {item.get('unit_checked', '')} | {item.get('topic_checked', '')}]")
            if ex.exercise_class:
                lines.append(f"   [{ex.exercise_class}" + (f" | checked: {ex.exercise_class_checked}]"
                                                         if ex.exercise_class_checked else "]"))
            if ex.statement_check or ex.answer_check:
                lines.append(f"   [statement: {ex.statement_check or '-'} | answer: {ex.answer_check or '-'}]")
            details = [d for d in (ex.defect, ex.severity, ex.category_exception) if d]
            if details or ex.review_notes:
                lines.append(f"   [review: {' | '.join(details)}" + (f" — {ex.review_notes}]" if ex.review_notes else "]"))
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
