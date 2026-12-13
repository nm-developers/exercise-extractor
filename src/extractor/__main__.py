"""Command-line entry point.

Usage:
    python -m extractor raw_data                 # every PDF/EPUB in a folder
    python -m extractor raw_data/book.pdf        # a single PDF (or .epub)
    python -m extractor raw_data -o my_output    # choose the output folder
    python -m extractor raw_data --skip-existing # skip books whose .json is already in the output folder
    python -m extractor raw_data --ocr           # OCR scanned PDFs first (saved as "<name> (OCR).pdf")
    python -m extractor raw_data --pdf-mineru      # scanned PDFs: read the exercise pages with MinerU instead
    python -m extractor raw_data --pdf-mineru-all  # all PDFs (scanned and digital) with MinerU
    python -m extractor raw_data --pdf-mineru --mineru-tier advanced   # higher MinerU quality (needs a GPU)
    python -m extractor raw_data --epub-formulas   # EPUBs: turn inline formula images into text
    python -m extractor raw_data --categorize    # add the AP unit and topic of each exercise (Ollama)

Every run ALSO saves a copy of all results in RAW_COPY_DIR ("exercises/raw_exercises"),
whatever output folder is chosen.
"""

import argparse
import sys
from contextlib import ExitStack
from pathlib import Path

from extractor import answers, exporter, formulas, ocr, parser, pdf_reader

# File types the extractor can read (PyMuPDF opens both).
SUPPORTED_EXTENSIONS = {".pdf", ".epub"}

# Folder that always receives a copy of every extraction (created if missing).
RAW_COPY_DIR = Path("exercises") / "raw_exercises"


def process_book(book_path: Path, out_dirs: list[Path], use_ocr: bool = False, use_formulas: bool = False,
                 categorize_model: str | None = None, mineru: str | None = None,
                 mineru_tier: str = "standard", example_count: int = 8) -> bool:
    """mineru: None, "scanned" (--pdf-mineru) or "all" (--pdf-mineru-all)."""
    """Extract one book. Returns True if results were saved, False if it was skipped.
    categorize_model: if given, categorize the exercises with this Ollama model (--categorize)."""
    with ExitStack() as stack:
        if use_formulas and book_path.suffix.lower() == ".epub":
            print(f"\n📘 {book_path.name}\n   🧮 Converting formula images to text (OCR can take a while the first time)...")
            temp_epub, stats = stack.enter_context(formulas.epub_with_formulas(book_path))
            print(f"   {stats.summary()}")
            return _process(book_path, out_dirs, use_ocr, source=temp_epub, announce=False,
                            categorize_model=categorize_model, example_count=example_count)
        return _process(book_path, out_dirs, use_ocr, categorize_model=categorize_model, mineru=mineru,
                        mineru_tier=mineru_tier, example_count=example_count)


def _process(book_path: Path, out_dirs: list[Path], use_ocr: bool, source: Path | None = None,
             announce: bool = True, categorize_model: str | None = None, mineru: str | None = None,
             mineru_tier: str = "standard", example_count: int = 8) -> bool:
    """`book_path` names the book; `source` is the file actually read (a temporary EPUB with formulas)."""
    if announce:
        print(f"\n📘 {book_path.name}")
    name = ocr.result_name(book_path)          # results keep the original book's name
    source = source or book_path

    if book_path.suffix.lower() == ".epub":
        print("   EPUB (text-based; page numbers depend on PyMuPDF's layout, not a printed edition)")
        book_type = pdf_reader.DIGITAL
    else:
        book_type = pdf_reader.detect_pdf_type(book_path)

    # --pdf-mineru: a scanned PDF is read with MinerU (its own text layer, if any, is not used).
    # --pdf-mineru-all: digital PDFs too (MinerU reads the page images; formulas come out as LaTeX).
    mineru_book = None
    is_pdf = book_path.suffix.lower() == ".pdf"
    if is_pdf and (mineru == "all" or (mineru == "scanned" and book_type != pdf_reader.DIGITAL)):
        from extractor.mineru_reader import MineruBook
        kind = "Digital" if book_type == pdf_reader.DIGITAL else "Scanned"
        print(f"   {kind} PDF — reading the exercise pages with MinerU")
        mineru_book = MineruBook(book_path, mineru_tier)

    # --ocr: create the "(OCR)" version of a scanned PDF and extract from it instead.
    elif use_ocr and book_type != pdf_reader.DIGITAL and not ocr.is_ocr_version(book_path):
        target = ocr.ocr_version_of(book_path)
        print(f"   🔎 Scanned PDF — running OCR (this can take several minutes)...")
        ocr.run_ocr(book_path, target)
        print(f"   ✔ OCR done, saved as: {target.name}")
        book_path, source, book_type = target, target, pdf_reader.SCANNED_OCR

    if book_type == pdf_reader.SCANNED and not mineru_book:
        print("   ⚠ Scanned PDF (images only, no text) — run with --pdf-mineru or --ocr to process it. Skipped.")
        return False
    if mineru_book:
        pass                                    # already announced
    elif ocr.is_ocr_version(book_path):
        print("   OCR version — processing (the OCR text may contain errors, especially in formulas).")
    elif book_type == pdf_reader.SCANNED_OCR:
        print("   ⚠ Scanned PDF with an OCR text layer — processing, but the text may contain errors.")
    elif book_path.suffix.lower() == ".pdf":
        print("   Digital PDF (real text)")

    sections = pdf_reader.find_exercise_sections(source)
    if not sections:
        print("   ⚠ No exercise sections found in the table of contents. Skipped.")
        return False
    answer_sections = pdf_reader.find_answer_sections(source)

    images: dict[str, bytes] = {}             # figures found in the exercise pages, by id
    if mineru_book:
        mineru_book.load([(s.start_page, s.end_page) for s in sections + answer_sections])

    def read(section, id_prefix: str = "p"):
        if mineru_book:
            return mineru_book.read_pages(section.start_page, section.end_page, images, id_prefix)
        # Small limits, so option images and formula lines that stayed images are kept too.
        return pdf_reader.read_pages(source, section.start_page, section.end_page, images=images,
                                     min_width=20, min_height=15, id_prefix=id_prefix)

    for section in sections:
        pages = read(section)
        section.exercises = parser.parse_section(pdf_reader.from_title(pages, section.title))
        print(f"   {section.title:<40} pages {section.start_page:>3}–{section.end_page:<3} → {len(section.exercises)} exercises")

    # Answers: read every solutions section and attach the answers to the exercises.
    all_answers: answers.Answers = {}
    for section in answer_sections:
        pages = pdf_reader.from_title(read(section, "a"), section.title)
        for key, items in answers.parse_answers(pages, section.title).items():
            all_answers.setdefault(key, {}).update(items)
    matched = answers.attach_answers(sections, all_answers)

    if categorize_model:
        _categorize(sections, book_path, name, out_dirs[0], categorize_model, example_count)

    for out_dir in out_dirs:
        exporter.save_images(sections, images, out_dir, name)
    exporter.image_paths(sections, name)
    for out_dir in out_dirs:
        exporter.save_json(sections, out_dir / f"{name}.json")
        exporter.save_txt(sections, out_dir / f"{name}.txt")
    total = sum(len(s.exercises) for s in sections)
    with_images = sum(1 for s in sections for ex in s.exercises if ex.images or ex.explanation_images)
    print(f"   ✅ {total} exercises saved ({matched} with answers, {with_images} with images)")
    return True


def _categorize(sections, book_path: Path, name: str, out_dir: Path, model: str, example_count: int) -> None:
    """--categorize: add the AP unit and topic to each exercise. Checked exercises in the output folder
    are shown to the model as examples; exercises already checked keep their first answer.
    If Ollama can't be used, the book is still saved, without categories."""
    from categorizer.core import CACHE_FOLDER, CategorizerError, categorize_book
    exporter.restore_checked(sections, out_dir / f"{name}.json")
    print(f"   🏷 Categorizing with {model}...")
    try:
        print("   " + categorize_book(sections, [book_path.parent.name, name],
                                      out_dir / CACHE_FOLDER / f"{name}.json", model=model,
                                      examples_folder=out_dir, example_count=example_count))
    except (CategorizerError, FileNotFoundError, ImportError) as error:
        print(f"   ⚠ Not categorized: {error}")


def main() -> None:
    arg_parser = argparse.ArgumentParser(allow_abbrev=False, description="Extract exercises from textbook PDFs and EPUBs.")
    arg_parser.add_argument("input", type=Path, help="A PDF/EPUB file or a folder of them")
    arg_parser.add_argument("-o", "--output", type=Path, default=Path("exercises"), help="Output folder (default: exercises)")
    arg_parser.add_argument(
        "--skip-existing",
        action="store_true",
        help="Skip books that already have a .json result in the output folder (e.g. to re-run only failed books)",
    )
    arg_parser.add_argument(
        "--ocr",
        action="store_true",
        help='OCR scanned PDFs before extracting them; the result is saved as "<name> (OCR).pdf" and reused later '
             "(needs OCRmyPDF, Tesseract and Ghostscript)",
    )
    mineru_group = arg_parser.add_mutually_exclusive_group()
    mineru_group.add_argument(
        "--pdf-mineru",
        action="store_true",
        help="Scanned PDFs only: read the exercise and answer pages with MinerU (local; formulas as LaTeX). "
             "Results are cached in <book folder>/.mineru_cache/",
    )
    mineru_group.add_argument(
        "--pdf-mineru-all",
        action="store_true",
        help="All PDFs, scanned and digital: read the exercise and answer pages with MinerU. EPUBs are not affected.",
    )
    arg_parser.add_argument(
        "--mineru-tier",
        choices=["flash", "basic", "standard", "advanced"],
        default="standard",
        help="MinerU quality level for --pdf-mineru / --pdf-mineru-all (default: standard; advanced needs a GPU). "
             "Cached pages read at a lower level are read again.",
    )
    arg_parser.add_argument(
        "--epub-formulas",
        action="store_true",
        help="EPUBs: replace inline formula images with text (alt text, file name, or math OCR with Pix2Text-MFR); "
             "results are cached per book",
    )
    arg_parser.add_argument(
        "--categorize",
        action="store_true",
        help="Add the AP unit and topic of each exercise, using a local Ollama model "
             "(reference: raw_data/AP_Reference_Database.xlsx)",
    )
    arg_parser.add_argument("--model", default="qwen3:8b", help="Ollama model for --categorize (default: qwen3:8b)")
    arg_parser.add_argument("--examples", type=int, default=8, metavar="N",
                            help="--categorize: number of checked exercises shown to the model as examples "
                                 "for each exercise (default: 8; 0 = none)")
    args = arg_parser.parse_args()

    if args.input.is_file():
        if args.input.suffix.lower() not in SUPPORTED_EXTENSIONS:
            sys.exit(f"Unsupported file type: {args.input.name} (use .pdf or .epub)")
        books = [args.input]
    elif args.input.is_dir():
        # Only files directly inside the folder (subfolders are ignored); .PDF/.EPUB also accepted.
        books = sorted(p for p in args.input.iterdir() if p.is_file() and p.suffix.lower() in SUPPORTED_EXTENSIONS)
    else:
        sys.exit(f"Not found: {args.input}")

    if not books:
        sys.exit(f"No PDF or EPUB files found in {args.input}")

    # If a book already has an "(OCR)" version, use that instead of the original (no second OCR run).
    # With MinerU the original is read, and "(OCR)" versions are left out.
    mineru = "all" if args.pdf_mineru_all else "scanned" if args.pdf_mineru else None
    if mineru:
        books = [b for b in books if not (ocr.is_ocr_version(b) and b.with_name(ocr.result_name(b) + b.suffix).is_file())]
    else:
        books = sorted({ocr.ocr_version_of(b) if not ocr.is_ocr_version(b) and ocr.ocr_version_of(b).is_file() else b
                        for b in books})

    # The chosen output folder + the raw copy folder (only once if they are the same folder).
    out_dirs = [args.output]
    if args.output.resolve() != RAW_COPY_DIR.resolve():
        out_dirs.append(RAW_COPY_DIR)
    for folder in out_dirs:
        folder.mkdir(parents=True, exist_ok=True)

    # Process every book; a book that fails (damaged file, unreadable content...) is
    # reported and skipped, so the remaining books are still processed.
    failed: list[tuple[Path, str]] = []
    already_done: list[Path] = []
    nothing_found: list[Path] = []
    for book in books:
        # --skip-existing: a book is done if its .json result is already in the chosen output folder.
        if args.skip_existing and (args.output / f"{ocr.result_name(book)}.json").is_file():
            print(f"\n📘 {book.name}\n   ⏭ Already extracted (found in {args.output}/) — skipped")
            already_done.append(book)
            continue
        try:
            if not process_book(book, out_dirs, use_ocr=args.ocr, use_formulas=args.epub_formulas,
                                categorize_model=args.model if args.categorize else None,
                                mineru=mineru, mineru_tier=args.mineru_tier, example_count=args.examples):
                nothing_found.append(book)
        except KeyboardInterrupt:
            raise
        except Exception as error:
            reason = f"{type(error).__name__}: {error}"
            print(f"   ❌ Could not process this file — skipped.\n      File:   {book}\n      Reason: {reason}")
            failed.append((book, reason))

    print("\nResults saved in: " + ", ".join(f"{folder}/" for folder in out_dirs))
    processed = len(books) - len(failed) - len(already_done) - len(nothing_found)
    summary = f"Books: {processed} extracted"
    if args.skip_existing:
        summary += f", {len(already_done)} already extracted (skipped)"
    summary += f", {len(nothing_found)} skipped (nothing to extract), {len(failed)} failed — {len(books)} in total"
    print(summary)
    if failed:
        print(f"\n⚠ {len(failed)} file(s) could not be processed:")
        for book, reason in failed:
            print(f"   - {book.name}\n     {reason}")


if __name__ == "__main__":
    main()
