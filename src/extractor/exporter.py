"""Step 5: save the extracted exercises."""

import json
from dataclasses import asdict
from pathlib import Path

from extractor.models import Section


def save_json(sections: list[Section], path: Path) -> None:
    data = [asdict(s) for s in sections]
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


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
            for letter, choice in ex.choices.items():
                lines.append(f"   ({letter}) {choice}")
            if ex.answer:
                lines.append(f"   ✔ Answer: ({ex.answer})")
            if ex.explanation:
                lines.append(f"   Explanation: {ex.explanation}")
        lines.append("")
    path.write_text("\n".join(lines), encoding="utf-8")
