"""Compare two formula readers on a book's formula images: pix2tex (current) vs Pix2Text-MFR.

Usage (in the 2026-extractor environment, from the project folder):

    python scripts/compare_formula_ocr.py "raw_data/raw_source/AP Calculus AB/<book>.epub"

It needs the book's formula cache (run the extractor with --formulas first): the pix2tex results
are taken from there. It takes a sample of formula images (half of them ones whose pix2tex result
was rejected), reads them with Pix2Text-MFR and writes an HTML page next to this script:
original image | pix2tex | Pix2Text-MFR. Open it in your browser.

The Pix2Text-MFR results are also saved in "<book folder>/.formula_cache/<book>.pix2text.json",
so they can be reused later. Nothing in the extractor changes.

Needs: pip install "optimum[onnxruntime]"   (the model downloads automatically the first time)
"""
import argparse
import base64
import html
import json
import random
import sys
import zipfile
from io import BytesIO
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from extractor.formulas import CACHE_FOLDER, _is_tiny, plausible_latex  # noqa: E402

MODEL = "breezedeus/pix2text-mfr"
BATCH = 8


def find_image(epub: zipfile.ZipFile, src: str) -> bytes | None:
    """The image a cache key ("images/x.jpg", relative to the HTML file) points to."""
    name = src.replace("../", "").lstrip("./")
    for entry in epub.namelist():
        if entry == name or entry.endswith("/" + name):
            return epub.read(entry)
    return None


def read_with_pix2text(images: list[bytes]) -> list[str]:
    from PIL import Image
    from transformers import TrOCRProcessor
    from optimum.onnxruntime import ORTModelForVision2Seq

    print("Loading Pix2Text-MFR (it downloads the first time)...")
    processor = TrOCRProcessor.from_pretrained(MODEL)
    model = ORTModelForVision2Seq.from_pretrained(MODEL, use_cache=False)
    results = []
    for i in range(0, len(images), BATCH):
        batch = [on_square(Image.open(BytesIO(b))) for b in images[i:i + BATCH]]
        pixel_values = processor(images=batch, return_tensors="pt").pixel_values
        ids = model.generate(pixel_values, max_new_tokens=256)
        results += processor.batch_decode(ids, skip_special_tokens=True)
        print(f"  {min(i + BATCH, len(images))}/{len(images)}", end="\r")
    print()
    return [r.strip() for r in results]


def on_square(image, margin: float = 0.1):
    """The formula centred on a white square, proportions unchanged. (The model resizes every image
    to a square: a wide formula would otherwise be stretched and its symbols distorted.)"""
    from PIL import Image
    if image.mode in ("RGBA", "LA", "P"):            # transparent background -> white
        image = image.convert("RGBA")
        white = Image.new("RGBA", image.size, "white")
        image = Image.alpha_composite(white, image)
    image = image.convert("RGB")
    side = int(max(image.size) * (1 + 2 * margin))
    canvas = Image.new("RGB", (side, side), "white")
    canvas.paste(image, ((side - image.width) // 2, (side - image.height) // 2))
    return canvas


def latex_cell(latex: str | None, ok: bool | None) -> str:
    if not latex:
        return '<td class="none">—</td>'
    mark = {True: '<span class="ok">✔ accepted</span>', False: '<span class="bad">✘ rejected</span>',
            None: ""}[ok]
    return (f'<td><div class="math">$${html.escape(latex)}$$</div>'
            f'<code>{html.escape(latex)}</code><br>{mark}</td>')


def write_report(rows, out: Path, book: str) -> None:
    body = "\n".join(
        f'<tr><td class="n">{i}</td><td><img src="data:image/png;base64,{img}"></td>'
        f'{latex_cell(old, old_ok)}{latex_cell(new, new_ok)}</tr>'
        for i, (img, old, old_ok, new, new_ok) in enumerate(rows, 1))
    out.write_text(f"""<!DOCTYPE html><html><head><meta charset="utf-8">
<title>Formula OCR comparison</title>
<link rel="stylesheet" href="https://cdn.jsdelivr.net/npm/katex@0.16.11/dist/katex.min.css">
<script defer src="https://cdn.jsdelivr.net/npm/katex@0.16.11/dist/katex.min.js"></script>
<script defer src="https://cdn.jsdelivr.net/npm/katex@0.16.11/dist/contrib/auto-render.min.js"
  onload="renderMathInElement(document.body, {{throwOnError: false}})"></script>
<style>
body {{ font-family: sans-serif; margin: 20px; }}
table {{ border-collapse: collapse; width: 100%; }}
td, th {{ border: 1px solid #ccc; padding: 8px; vertical-align: top; }}
th {{ background: #f0f0f0; position: sticky; top: 0; }}
td img {{ max-width: 380px; }}
code {{ font-size: 11px; color: #666; word-break: break-all; }}
.ok {{ color: green; font-size: 12px; }} .bad {{ color: #c00; font-size: 12px; }}
.n, .none {{ color: #999; }}
</style></head><body>
<h2>Formula OCR comparison — {html.escape(book)}</h2>
<p>"accepted / rejected" = what the extractor's plausibility check says about each result.</p>
<table><tr><th>#</th><th>Original image</th><th>pix2tex (current)</th><th>Pix2Text-MFR (new)</th></tr>
{body}
</table></body></html>""", encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("epub", type=Path)
    parser.add_argument("--sample", type=int, default=200, help="number of images (default 200)")
    parser.add_argument("--seed", type=int, default=1)
    args = parser.parse_args()

    cache_file = args.epub.parent / CACHE_FOLDER / f"{args.epub.stem}.json"
    if not cache_file.is_file():
        sys.exit(f"No formula cache found ({cache_file}). Run the extractor with --formulas first.")
    cache = json.loads(cache_file.read_text(encoding="utf-8"))

    with zipfile.ZipFile(args.epub) as epub:
        items = []
        for src, value in cache.items():
            image = find_image(epub, src)
            if image is not None:
                old = value.strip().strip("$") if isinstance(value, str) else ""
                items.append((src, image, old, plausible_latex(old, tiny=_is_tiny(image)) if old else False))

    rejected = [it for it in items if not it[3]]
    accepted = [it for it in items if it[3]]
    rng = random.Random(args.seed)
    half = args.sample // 2
    sample = rng.sample(rejected, min(half, len(rejected)))
    sample += rng.sample(accepted, min(args.sample - len(sample), len(accepted)))
    print(f"{len(items)} formula images in the cache ({len(rejected)} rejected); comparing {len(sample)}.")

    new_results = read_with_pix2text([it[1] for it in sample])

    p2t_file = cache_file.with_name(f"{args.epub.stem}.pix2text.json")
    p2t_cache = json.loads(p2t_file.read_text(encoding="utf-8")) if p2t_file.is_file() else {}
    rows, better = [], 0
    for (src, image, old, old_ok), new in zip(sample, new_results):
        p2t_cache[src] = new
        new_ok = plausible_latex(new, tiny=_is_tiny(image)) if new else False
        better += new_ok and not old_ok
        rows.append((base64.b64encode(_as_png(image)).decode(), old, old_ok, new, new_ok))
    p2t_file.write_text(json.dumps(p2t_cache, ensure_ascii=False, indent=1), encoding="utf-8")

    out = Path(__file__).resolve().parent / f"compare_formula_ocr - {args.epub.stem}.html"
    write_report(rows, out, args.epub.stem)
    print(f"Accepted by the check: pix2tex {sum(r[2] for r in rows)}, Pix2Text-MFR {sum(r[4] for r in rows)} "
          f"(Pix2Text-MFR accepted where pix2tex was rejected: {better}).")
    print(f"Report: {out}")


def _as_png(image: bytes) -> bytes:
    from PIL import Image
    buffer = BytesIO()
    Image.open(BytesIO(image)).convert("RGB").save(buffer, "PNG")
    return buffer.getvalue()


if __name__ == "__main__":
    main()
