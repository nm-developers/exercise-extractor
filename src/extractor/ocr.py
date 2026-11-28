"""Optional OCR step (--ocr): add a real text layer to scanned PDFs with OCRmyPDF.

The original PDF is never modified. The OCR'd version is saved next to it with a tag,
e.g. "Book.pdf" -> "Book (OCR).pdf", and reused on later runs instead of running OCR again.

Requires:  pip install -e ".[ocr]"  plus the programs Tesseract and Ghostscript.
"""

import shutil
import tempfile
from pathlib import Path

OCR_TAG = " (OCR)"


def is_ocr_version(path: Path) -> bool:
    """True for a file created by this step, e.g. "Book (OCR).pdf"."""
    return path.stem.endswith(OCR_TAG)


def ocr_version_of(path: Path) -> Path:
    """Where the OCR'd version of a book is (or will be) saved."""
    return path.with_name(f"{path.stem}{OCR_TAG}{path.suffix}")


def result_name(path: Path) -> str:
    """Name for the .json/.txt results: the original book's name, without the OCR tag."""
    return path.stem.removesuffix(OCR_TAG)


def run_ocr(source: Path, target: Path, language: str = "eng") -> None:
    """Create `target` = `source` with a new OCR text layer. `source` is left untouched.

    --redo-ocr mode: pages without text get OCR'd, and an old OCR layer (if any) is replaced.
    The result is written to a temporary file first, so a failed run leaves no broken file behind.
    """
    try:
        import ocrmypdf
    except ImportError:
        raise RuntimeError('OCRmyPDF is not installed. Run: pip install -e ".[ocr]"') from None

    with tempfile.TemporaryDirectory() as tmp:
        temp_output = Path(tmp) / target.name
        ocrmypdf.ocr(source, temp_output, language=language, redo_ocr=True, progress_bar=False)
        shutil.move(temp_output, target)
