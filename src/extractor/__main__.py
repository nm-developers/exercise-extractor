"""Command-line entry point.

Usage:
    python -m extractor raw_data                 # every PDF in a folder
    python -m extractor raw_data/book.pdf        # a single PDF
    python -m extractor raw_data -o my_output    # choose the output folder

Every run ALSO saves a copy of all results in RAW_COPY_DIR ("exercises/raw_exercises"),
whatever output folder is chosen.
"""

import argparse
import sys
from pathlib import Path

from extractor import answers, exporter, parser, pdf_reader

# Folder that always receives a copy of every extraction (created if missing).
RAW_COPY_DIR = Path("exercises") / "raw_exercises"


def process_pdf(pdf_path: Path, out_dirs: list[Path]) -> None:
    print(f"\n📘 {pdf_path.name}")

    pdf_type = pdf_reader.detect_pdf_type(pdf_path)
    if pdf_type == pdf_reader.SCANNED:
        print("   ⚠ Scanned PDF (images only, no text) — needs OCR. Skipped.")
        return
    if pdf_type == pdf_reader.SCANNED_OCR:
        print("   ⚠ Scanned PDF with an OCR text layer — processing, but the text may contain errors.")
    else:
        print("   Digital PDF (real text)")

    sections = pdf_reader.find_exercise_sections(pdf_path)
    if not sections:
        print("   ⚠ No exercise sections found in the table of contents. Skipped.")
        return

    for section in sections:
        pages = pdf_reader.read_pages(pdf_path, section.start_page, section.end_page)
        section.exercises = parser.parse_section(pages)
        print(f"   {section.title:<40} pages {section.start_page:>3}–{section.end_page:<3} → {len(section.exercises)} exercises")

    # Answers: read every solutions section and attach the answers to the exercises.
    all_answers: answers.Answers = {}
    for section in pdf_reader.find_answer_sections(pdf_path):
        pages = pdf_reader.read_pages(pdf_path, section.start_page, section.end_page)
        for key, items in answers.parse_answers(pages, section.title).items():
            all_answers.setdefault(key, {}).update(items)
    matched = answers.attach_answers(sections, all_answers)

    for out_dir in out_dirs:
        exporter.save_json(sections, out_dir / f"{pdf_path.stem}.json")
        exporter.save_txt(sections, out_dir / f"{pdf_path.stem}.txt")
    total = sum(len(s.exercises) for s in sections)
    print(f"   ✅ {total} exercises saved ({matched} with answers)")


def main() -> None:
    arg_parser = argparse.ArgumentParser(description="Extract exercises from textbook PDFs.")
    arg_parser.add_argument("input", type=Path, help="A PDF file or a folder of PDFs")
    arg_parser.add_argument("-o", "--output", type=Path, default=Path("exercises"), help="Output folder (default: exercises)")
    args = arg_parser.parse_args()

    if args.input.is_file():
        pdfs = [args.input]
    elif args.input.is_dir():
        pdfs = sorted(args.input.glob("*.pdf"))
    else:
        sys.exit(f"Not found: {args.input}")

    if not pdfs:
        sys.exit(f"No PDF files found in {args.input}")

    # The chosen output folder + the raw copy folder (only once if they are the same folder).
    out_dirs = [args.output]
    if args.output.resolve() != RAW_COPY_DIR.resolve():
        out_dirs.append(RAW_COPY_DIR)
    for folder in out_dirs:
        folder.mkdir(parents=True, exist_ok=True)

    for pdf in pdfs:
        process_pdf(pdf, out_dirs)
    print("\nResults saved in: " + ", ".join(f"{folder}/" for folder in out_dirs))


if __name__ == "__main__":
    main()
