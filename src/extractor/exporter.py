"""Step 5: save the extracted exercises."""

import json
from dataclasses import asdict
from pathlib import Path

from extractor.ids import exercise_ids
from extractor.items import extracted_items
from extractor.models import Exercise, Section, exercise_class_of, question_type_of


# Everything set by hand in the viewer (--edit): kept when the extractor or the categorizer rewrites the file.
CHECKED_FIELDS = ("unit_checked", "topic_checked", "exercise_class_checked", "question_type_checked",
                  "statement_check", "statement_fixed", "answer_check", "answer_fixed",
                  "explanation_check", "explanation_fixed", "figures_check", "defect", "severity", "category_exception",
                  "review_notes", "items_checked")


def save_json(sections: list[Section], path: Path, merge: bool = False) -> str:
    """Write the results. Each exercise gets its class (Practice Test / Topic Exercise) from its section
    title, its question type (MCQ / FRQ), its ID ("TPR22-01-IA05", see ids.py) and, for a free-response
    question split into items, its "stem", "item_texts" and "item_explanations" (see items.py).

    If the file already exists:
    - merge=True (the extractor's default): the existing file is kept as it is, and only what it lacks is
      added: fields it doesn't have or that are empty (a new field like "question_type", an answer found
      now...), and exercises or sections it doesn't have. Nothing in it is changed or removed.
    - merge=False (extractor --refresh, the categorizer): the new results replace it, but everything set by
      hand in the viewer (CHECKED_FIELDS) is copied into them (matched by section, part and number).
    Returns a one-line summary of what was done. (Save the .json before the .txt.)"""
    existing = _read(path) if merge else None
    if existing is None:
        _keep_checked(sections, path)
    for section, ids in zip(sections, exercise_ids(path.stem, sections)):
        for ex, exercise_id in zip(section.exercises, ids):
            ex.exercise_class = ex.exercise_class or exercise_class_of(section.title)  # Practice Test / Topic
            ex.question_type = question_type_of(ex)                                   # MCQ / FRQ
            ex.stem, ex.item_texts, ex.item_explanations = extracted_items(ex)        # FRQ items A, B...
            ex.exercise_id = exercise_id                                              # "TPR22-01-IA05"
            ex.choices = dict(sorted(ex.choices.items()))   # (A), (B), (C), (D), even if read column by column
    data = [asdict(s) for s in sections]
    for section in data:                             # the ID first in each exercise, for easy reading
        section["exercises"] = [{"exercise_id": e.pop("exercise_id"), **e} for e in section["exercises"]]
    summary = "saved"
    if existing is not None:
        data, summary = _merge(existing, data)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return summary


# Lists of images go with their text: filled only when the text is filled in the same merge (an image list
# without the text's [[IMG:...]] markers would show the images out of place).
IMAGES_OF = {"images": "text", "explanation_images": "explanation"}


def _read(path: Path) -> list | None:
    """The existing results file, or None (missing or not a results file)."""
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, list) and all(isinstance(s, dict) and "exercises" in s for s in data) else None
    except (ValueError, OSError):
        return None


def _empty(value) -> bool:
    return value is None or value == "" or value == [] or value == {}


def _merge(old: list[dict], new: list[dict]) -> tuple[list[dict], str]:
    """The old results with what they lack taken from the new ones (see save_json). Exercises are matched
    by section title, part and number."""
    fields = exercises = 0
    sections = {s.get("title"): s for s in old}
    for new_section in new:
        old_section = sections.get(new_section["title"])
        if old_section is None:                          # a section the old file doesn't have
            old.append(new_section)
            exercises += len(new_section["exercises"])
            continue
        by_key = {(e.get("part"), e.get("number")): e for e in old_section["exercises"]}
        for new_ex in new_section["exercises"]:
            old_ex = by_key.get((new_ex.get("part"), new_ex.get("number")))
            if old_ex is None:                           # an exercise the old file doesn't have
                old_section["exercises"].append(new_ex)
                exercises += 1
                continue
            filled = set()
            for key, value in new_ex.items():
                if key in IMAGES_OF or _empty(value) or not _empty(old_ex.get(key)):
                    continue
                old_ex[key] = value
                filled.add(key)
            for key, text in IMAGES_OF.items():          # images only together with their text
                if text in filled and _empty(old_ex.get(key)) and not _empty(new_ex.get(key)):
                    old_ex[key] = new_ex[key]
                    filled.add(key)
            fields += len(filled)
    return old, (f"existing file kept; added {fields} missing field(s)"
                 + (f" and {exercises} new exercise(s)" if exercises else "") + " (--refresh replaces the extraction)")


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


def save_images(sections: list[Section], images: dict[str, bytes], out_dir: Path, name: str,
                overwrite: bool = True) -> None:
    """Save the images used by the exercises as PNG files in "<out_dir>/<name>_images/".
    overwrite=False (when the existing results are kept): images already there are not replaced."""
    used = {image_id for s in sections for ex in s.exercises for image_id in ex.images + ex.explanation_images}
    if not used:
        return
    folder = out_dir / f"{name}_images"
    folder.mkdir(parents=True, exist_ok=True)
    for image_id in used:
        file = folder / f"{image_id}.png"
        if overwrite or not file.exists():
            file.write_bytes(images[image_id])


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
            if ex.question_type:
                lines.append(f"   [{ex.question_type}" + (f" | checked: {ex.question_type_checked}]"
                                                        if ex.question_type_checked else "]"))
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
