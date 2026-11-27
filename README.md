# Textbook Exercise Extractor

Extracts exercises **and their answers** from textbook PDFs and EPUBs, saves them as readable text and structured JSON, and lets you browse them in a web viewer.

## How it works

1. **Find exercise sections** using the PDF's table of contents (bookmarks), e.g. *"Chapter 3 Review Questions"* or *"Practice Test 1"*.
2. **Split them into exercises**: numbered questions, multiple-choice options (A)–(E), sub-parts (a), (b) and sub-items i., ii., and shared context ("Questions 5 and 6 refer to…").
3. **Find answer sections** (e.g. *"Solutions to Chapter Review Questions"*) and attach each answer and explanation to its exercise.
4. **Save** one `.json` and one `.txt` file per PDF.
5. **Browse** the results in a Streamlit viewer.

## Project structure

```
exercise-extractor/
├── pyproject.toml          # project metadata and dependencies
├── src/
│   ├── extractor/          # PDF → exercises
│   │   ├── __main__.py     # command-line entry point
│   │   ├── models.py       # Exercise and Section data classes
│   │   ├── pdf_reader.py   # table of contents and page text
│   │   ├── parser.py       # text → exercises
│   │   ├── answers.py      # solutions → answers attached to exercises
│   │   └── exporter.py     # save .json / .txt
│   └── viewer/             # browse the results
│       ├── __main__.py     # `python -m viewer` launches the app
│       ├── loader.py       # read and filter the JSON files
│       └── app.py          # Streamlit interface
├── raw_data/               # PDFs / EPUBs (not tracked by Git)
└── exercises/              # output (not tracked by Git)
    └── raw_exercises/      # automatic copy of every extraction
```

## Setup

```bash
conda create -n 2026-extractor python=3.12
conda activate 2026-extractor
pip install -e ".[viewer]"
```

## Usage

```bash
python -m extractor raw_data                  # all PDFs/EPUBs in a folder
python -m extractor raw_data/book.pdf         # a single PDF (or .epub)
python -m extractor raw_data -o results       # custom output folder

python -m viewer                              # open the viewer in the browser
```

Every extraction is also copied to `exercises/raw_exercises/` (created automatically), whatever output folder you choose.

## Known limitations

- Equations and figures that are images in the PDF are not extracted (their text is missing).
- Scanned PDFs are detected and skipped (they would need OCR). Scans that already have an OCR text layer are processed, with a warning, since their text may contain errors.
- Books without a table of contents are not supported yet.
- EPUB page numbers come from PyMuPDF's layout, so they don't match a printed edition.
