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
    python -m extractor raw_data --format standard  # force a book format (default: auto, see formats.py)
    python -m extractor raw_data --refresh       # replace the existing results with this extraction

If a book's results already exist in the output folder, they are kept as they are: only what they lack
is added (new fields like "question_type", empty fields filled, new exercises). --refresh replaces the
extracted fields with this run's extraction instead (hand checks from the viewer are still kept).

Every run ALSO saves a copy of all results in RAW_COPY_DIR ("exercises/raw_exercises"),
whatever output folder is chosen (always this run's extraction).
"""

import argparse
import re
import sys
from contextlib import ExitStack
from pathlib import Path

from extractor import answers, digital_reader, exporter, formats, formulas, ocr, parser, pdf_reader
from extractor.models import Section

# File types the extractor can read (PyMuPDF opens both).
SUPPORTED_EXTENSIONS = {".pdf", ".epub"}

# Folder that always receives a copy of every extraction (created if missing).
RAW_COPY_DIR = Path("exercises") / "raw_exercises"


def process_book(book_path: Path, out_dirs: list[Path], use_ocr: bool = False, use_formulas: bool = False,
                 categorize_model: str | None = None, mineru: str | None = None,
                 mineru_tier: str = "standard", example_count: int = 8, book_format: str | None = None,
                 refresh: bool = False) -> bool:
    """mineru: None, "scanned" (--pdf-mineru) or "all" (--pdf-mineru-all). book_format: --format.
    refresh: --refresh (replace existing results instead of only adding what they lack)."""
    """Extract one book. Returns True if results were saved, False if it was skipped.
    categorize_model: if given, categorize the exercises with this Ollama model (--categorize)."""
    with ExitStack() as stack:
        if use_formulas and book_path.suffix.lower() == ".epub":
            print(f"\n📘 {book_path.name}\n   🧮 Converting formula images to text (OCR can take a while the first time)...")
            # The format is needed already here (how to read the alt texts); _process chooses it the same way.
            spoken = formats.choose_format(ocr.result_name(book_path), book_format)[0].spoken_formulas
            temp_epub, stats = stack.enter_context(formulas.epub_with_formulas(book_path, spoken_alt=spoken))
            print(f"   {stats.summary()}")
            return _process(book_path, out_dirs, use_ocr, source=temp_epub, announce=False,
                            categorize_model=categorize_model, example_count=example_count, book_format=book_format,
                            refresh=refresh)
        return _process(book_path, out_dirs, use_ocr, categorize_model=categorize_model, mineru=mineru,
                        mineru_tier=mineru_tier, example_count=example_count, book_format=book_format,
                        refresh=refresh)


def _process(book_path: Path, out_dirs: list[Path], use_ocr: bool, source: Path | None = None,
             announce: bool = True, categorize_model: str | None = None, mineru: str | None = None,
             mineru_tier: str = "standard", example_count: int = 8, book_format: str | None = None,
             refresh: bool = False) -> bool:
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

    # The book's format (formats.py): its own reading rules, chosen from --format, the reference workbook,
    # a look at the first exercise pages, or "standard".
    sections = pdf_reader.find_exercise_sections(source)
    book_format, why = formats.choose_format(name, book_format, _sample_text(source, sections))
    print(f"   📐 Format: {book_format.name} ({why})")
    if book_format.skip_section_titles:
        sections = [s for s in sections if not book_format.skip_section_titles.search(s.title)]
    digital_cards = book_format.reader == "digital-cards" and book_type == pdf_reader.DIGITAL \
        and book_path.suffix.lower() == ".pdf"
    if digital_cards and mineru_book:
        print("   (MinerU not used: this format reads the PDF's own text, with formulas rebuilt as LaTeX)")
        mineru_book = None
    if mineru_book:
        mineru_book.parse_mode = book_format.mineru_parse_mode
    if not sections:
        print("   ⚠ No exercise sections found in the table of contents. Skipped.")
        return False
    answer_sections = pdf_reader.find_answer_sections(source)

    images: dict[str, bytes] = {}             # figures found in the exercise pages, by id
    if mineru_book:
        mineru_book.load([(s.start_page, s.end_page) for s in sections + answer_sections])

    # Card layout: the question pages are read from the PDF's text; their formulas that can't be rebuilt with
    # confidence go to MinerU's math OCR (formula_ids). The answer pages (ordinary text full of formulas)
    # are read by MinerU — from its cache when there is one. So is the wording of the questions, when it
    # agrees with the PDF (card_statements.py).
    formula_ids: set[str] = set()
    formula_characters: dict[str, str] = {}
    answer_reader = None
    statement_reader = None
    if digital_cards:
        from extractor.mineru_reader import MineruBook
        statement_reader = MineruBook(book_path, mineru_tier, book_format.mineru_parse_mode)
        try:
            statement_reader.load([(s.start_page, s.end_page) for s in sections])
        except RuntimeError as error:                # MinerU not installed and the pages not cached
            print(f"   ⚠ Questions read from the PDF's text only, without MinerU ({error})")
            statement_reader = None
    if digital_cards and answer_sections:
        from extractor.mineru_reader import MineruBook
        answer_reader = MineruBook(book_path, mineru_tier, book_format.mineru_parse_mode)
        try:
            answer_reader.load([(s.start_page, s.end_page) for s in answer_sections])
        except RuntimeError as error:                # MinerU not installed and the pages not cached
            print(f"   ⚠ Answer pages read from the PDF's text instead of MinerU ({error})")
            answer_reader = None

    def read(section, id_prefix: str = "p"):
        if digital_cards and id_prefix == "a" and answer_reader:
            return answer_reader.read_pages(section.start_page, section.end_page, images, id_prefix)
        if digital_cards:
            return digital_reader.read_pages(source, section.start_page, section.end_page, images, id_prefix,
                                             formulas=formula_ids, formula_characters=formula_characters)
        if mineru_book:
            return mineru_book.read_pages(section.start_page, section.end_page, images, id_prefix)
        # Small limits, so option images and formula lines that stayed images are kept too.
        return pdf_reader.read_pages(source, section.start_page, section.end_page, images=images,
                                     min_width=20, min_height=15, id_prefix=id_prefix)

    for section in sections:
        pages = read(section)
        if book_format.answers_after_section:
            pages = _with_page_before_answers(section, answer_sections, pages, read)
        section.exercises = parser.parse_section(pdf_reader.from_title(pages, section.title),
                                                 shared_context=book_format.shared_context)
        print(f"   {section.title:<40} pages {section.start_page:>3}–{section.end_page:<3} → {len(section.exercises)} exercises")
    if statement_reader:
        _statements_from_mineru(sections, statement_reader, formula_characters)

    # Answers: read every solutions section and attach the answers to the exercises.
    all_answers: answers.Answers = {}
    matched = 0
    for section in answer_sections:
        pages = pdf_reader.from_title(read(section, "a"), section.title)
        if book_format.answers_after_section:
            # Untitled "Answer Explanations": the answers of the exercise section that ends right before it.
            paired = _section_before(sections, section)
            if paired:
                found = answers.parse_answers(pages, paired.title, book_format.answer_letter_without_space,
                                              book_format.answers_skip_numbers)
                matched += answers.attach_answers([paired], found)
                continue
        for key, items in answers.parse_answers(pages, section.title).items():
            all_answers.setdefault(key, {}).update(items)
    matched += answers.attach_answers(sections, all_answers)
    if book_format.same_question_answers:
        matched += answers.copy_same_question_answers(sections)
    if book_format.drop_review_notes:
        answers.drop_review_notes(sections)
    if formula_ids:
        _formulas_from_images(sections, images, formula_ids, book_path, mineru_tier)

    if categorize_model:
        _categorize(sections, book_path, name, out_dirs[0], categorize_model, example_count)

    # The chosen output folder keeps existing results (only what they lack is added) unless --refresh;
    # the raw copy folder always gets this run's extraction.
    keep = lambda out_dir: not refresh and out_dir.resolve() != RAW_COPY_DIR.resolve()
    for out_dir in out_dirs:
        exporter.save_images(sections, images, out_dir, name, overwrite=not keep(out_dir))
    exporter.image_paths(sections, name)
    for out_dir in out_dirs:
        json_path = out_dir / f"{name}.json"
        summary = exporter.save_json(sections, json_path, merge=keep(out_dir))
        exporter.save_txt(exporter.load_sections(json_path), out_dir / f"{name}.txt")
        if keep(out_dir) and summary != "saved":
            print(f"   🔒 {out_dir}: {summary}")
    total = sum(len(s.exercises) for s in sections)
    with_images = sum(1 for s in sections for ex in s.exercises if ex.images or ex.explanation_images)
    print(f"   ✅ {total} exercises saved ({matched} with answers, {with_images} with images)")
    return True


def _statements_from_mineru(sections, reader, formula_characters: dict[str, str]) -> None:
    """The questions' wording as MinerU reads it, where it agrees with the PDF's text (card_statements.py)."""
    from extractor import card_statements
    total, full, left = 0, 0, []
    for section in sections:
        pages = {n: text.splitlines() for n, text in reader.read_pages(section.start_page, section.end_page, {})}
        report = card_statements.improve(section.exercises, pages, formula_characters)
        for k, problems in report.items():
            total, full = total + 1, full + (not problems)
            if problems:
                left.append(f"{section.title}, {section.exercises[k].number} (page {section.exercises[k].page})")
    print(f"   📝 Questions: {full} of {total} written as MinerU reads them")
    if left:
        print(f"      from the PDF's text, all or in part (worth a look): {'; '.join(left)}")


def _formulas_from_images(sections, images: dict[str, bytes], formula_ids: set[str], book_path: Path,
                          tier: str) -> None:
    """Formula images (formulas not rebuilt with confidence) -> LaTeX read by MinerU, in place of the image."""
    from extractor.mineru_reader import CACHE_FOLDER, formulas_to_latex
    used = {i for s in sections for ex in s.exercises for i in ex.images + ex.explanation_images}
    crops = {i: images[i] for i in formula_ids if i in images and i in used}
    if not crops:
        return
    cache = book_path.parent / CACHE_FOLDER / f"{book_path.stem}.formulas.json"
    found = formulas_to_latex(crops, cache, tier)
    for section in sections:
        for ex in section.exercises:
            for image_id, text in found.items():
                marker = re.compile(r"\s*\[\[IMG:" + re.escape(image_id) + r"\]\]\s*")
                put = lambda value: marker.sub(lambda m: f" {text} ", value).strip() if value else value
                ex.text, ex.context, ex.explanation = put(ex.text), put(ex.context), put(ex.explanation)
                ex.choices = {k: put(v) for k, v in ex.choices.items()}
                ex.images = [i for i in ex.images if i != image_id]
                ex.explanation_images = [i for i in ex.explanation_images if i != image_id]
    for image_id in found:
        images.pop(image_id, None)
    print(f"   🧮 Formulas: {len(found)} of {len(crops)} formula images turned into LaTeX by MinerU")


def _with_page_before_answers(section, answer_sections, pages, read):
    """An answer section can start in the middle of a page: that page's first part (before the "Answer
    Explanations" heading) still belongs to the exercise section that ends just before it."""
    following = next((a for a in answer_sections if a.start_page == section.end_page + 1), None)
    if not following:
        return pages
    shared = Section(title=section.title, start_page=following.start_page, end_page=following.start_page)
    extra = read(shared)
    if not extra:
        return pages
    number, text = extra[0]
    lines = text.splitlines()
    cut = next((i for i, line in enumerate(lines)
                if line.strip().rstrip("*").strip().lower() == following.title.lower()), None)
    if not cut:                                    # heading at the top of the page (or not found): nothing to add
        return pages
    return pages + [(number, "\n".join(lines[:cut]))]


def _section_before(sections, answer_section):
    """The exercise section that ends on the page before the answer section starts (or on its page)."""
    before = [s for s in sections if s.start_page < answer_section.start_page
              and answer_section.start_page - 1 <= s.end_page <= answer_section.start_page]
    return max(before, key=lambda s: s.start_page) if before else None


def _sample_text(source: Path, sections) -> str:
    """Text of the first pages of the exercise sections (for recognizing the book's format)."""
    try:
        import pymupdf
        with pymupdf.open(source) as doc:
            pages = [n for s in sections for n in range(s.start_page, s.end_page + 1)][:formats.SAMPLE_PAGES]
            return "\n".join(doc[n - 1].get_text() for n in pages if 0 < n <= doc.page_count)
    except Exception:
        return ""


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
                                      examples_folder=out_dir, example_count=example_count,
                                      images_folder=out_dir / f"{name}_images"))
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
    arg_parser.add_argument("--refresh", action="store_true",
                            help="If the book's results already exist in the output folder, replace the extracted "
                                 "fields with this run's extraction (hand checks from the viewer are kept). Without "
                                 "it, existing results are kept and only what they lack is added.")
    arg_parser.add_argument("--format", choices=["auto", *formats.FORMATS], default="auto",
                            help="Book format (page layout rules, see src/extractor/formats.py). Default: auto = the "
                                 "\"Format\" column of raw_data/AP_Reference_Database.xlsx, else recognized from the pages, "
                                 "else standard")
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
                                mineru=mineru, mineru_tier=args.mineru_tier, example_count=args.examples,
                                book_format=args.format, refresh=args.refresh):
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
