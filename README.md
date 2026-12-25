# Textbook Exercise Extractor

Extracts exercises **and their answers** from textbook PDFs and EPUBs, saves them as readable text and structured JSON, and lets you browse them in a web viewer.

## How it works

1. **Find exercise sections** using the book's table of contents (bookmarks), e.g. *"Chapter 3 Review Questions"*, *"Limits Drill 1"* or *"Practice Test 1"*.
2. **Split them into exercises**: numbered questions, multiple-choice options (A)–(E), sub-parts (a), (b), sub-items i., ii., and shared context ("Questions 5 and 6 refer to…").
3. **Find answer sections** (e.g. *"Solutions to Chapter Review Questions"*, *"… Answers and Explanations"*) and attach each answer and explanation to its exercise. Answer pages headed "Answers and Explanations to Section II" are read as Section II, and if OCR loses one answer number ("17. B …" then "19. D …"), the following answers are still read (the lost answer's text stays at the end of the previous one). OCR slips fixed in explanations: a paragraph joined to the last row of a table goes back on its own line, a formula repeated twice in a row is kept once, and a limit variable "h" read as "b" (`lim_{b→0}` while the question has `lim_{h→0}`) is set back to "h". Options are saved in order (A), (B), (C), (D).
4. **Save** one `.json` and one `.txt` file per book, plus the exercises' **figures** as PNG files.
5. **Browse** the results in a Streamlit viewer, grouped by subject (one subfolder per subject), with figures and rendered formulas.

Optionally, scanned PDFs can be read with MinerU (`--pdf-mineru`) or OCR'd first (`--ocr`), and formula images in EPUBs can be converted to text (`--epub-formulas`).

## Project structure

```
exercise-extractor/
├── pyproject.toml          # project metadata and dependencies
├── src/
│   ├── extractor/          # books → exercises
│   │   ├── __main__.py     # command-line entry point
│   │   ├── models.py       # Exercise and Section data classes
│   │   ├── pdf_reader.py   # table of contents, page text, scan detection
│   │   ├── formats.py      # book formats: reading rules per page layout
│   │   ├── digital_reader.py # "TPR-digital" pages (question cards) → text
│   │   ├── card_statements.py # "TPR-digital": the questions' wording as MinerU reads it, checked
│   │   ├── pdf_math.py     # formulas of digital PDFs: glyph positions → LaTeX
│   │   ├── spoken_math.py  # "barrons" EPUBs: spoken formula descriptions (alt text) → LaTeX
│   │   ├── parser.py       # text → exercises
│   │   ├── answers.py      # solutions → answers attached to exercises
│   │   ├── ocr.py          # optional OCR step for scanned PDFs (Tesseract)
│   │   ├── mineru_reader.py # optional MinerU reader for PDFs
│   │   ├── formulas.py     # optional formula-image → text step for EPUBs
│   │   └── exporter.py     # save .json / .txt
│   ├── categorizer/        # optional: AP unit and topic of each exercise (Ollama)
│   │   ├── __main__.py     # `python -m categorizer <folder>`: categorize existing results
│   │   ├── core.py         # categorize one book
│   │   ├── matcher.py      # asks the Ollama model for the topic of an exercise
│   │   ├── figures.py      # figure descriptions (<image>.txt) used in the prompts
│   │   ├── describe.py     # `python -m categorizer.describe <folder>`: write them (vision model)
│   │   └── reference.py    # reads raw_data/AP_Reference_Database.xlsx (courses, units, topics)
│   └── viewer/             # browse the results
│       ├── __main__.py     # `python -m viewer` launches the app
│       ├── loader.py       # find, read and filter the JSON files
│       └── app.py          # Streamlit interface
├── raw_data/               # books (contents not tracked by Git)
├── exercises/              # output (contents not tracked by Git)
│   ├── <book>.json / .txt  # results
│   ├── <book>_images/      # figures used by the exercises
│   └── raw_exercises/      # automatic copy of every extraction
└── generated_exercises/    # generator output (contents not tracked by Git)
```

## Setup

Requires **Python 3.12+**. Choose one of the two ways below.

### With conda

```bash
conda create -n 2026-extractor python=3.12
conda activate 2026-extractor
pip install -e ".[viewer]"
```

### Without conda (Python's built-in `venv`)

Install Python 3.12+ from [python.org](https://www.python.org/downloads/) (on Windows, tick *"Add python.exe to PATH"* during installation). Then, in the repository folder:

```bash
python -m venv .venv
```

Activate the environment — do this every time you open a new terminal:

| System | Command |
|---|---|
| Windows (PowerShell) | `.venv\Scripts\Activate.ps1` |
| Windows (cmd) | `.venv\Scripts\activate.bat` |
| Linux / macOS | `source .venv/bin/activate` |

Then install the project:

```bash
pip install -e ".[viewer]"
```

> Add `.venv/` to `.gitignore` so the environment is not committed.

### Optional: OCR support

Needed only for `--ocr`:

1. Install the Python part: `pip install -e ".[viewer,ocr]"`
2. Install two programs on the computer (they are not Python packages):
   - **Tesseract** (the OCR engine) — English language data included by default
   - **Ghostscript** (PDF processing)
3. Make sure both are on the `PATH`: `tesseract --version` and `gswin64c --version` (Windows) or `gs --version` (Linux/macOS) must print a version.

### Optional: MinerU (scanned books)

Needed only for `--pdf-mineru` / `--pdf-mineru-all`: `pip install -e ".[mineru]"`. MinerU runs **locally**; its models (a few GB) are downloaded the first time it runs.

### Optional: formula support

Needed only for `--epub-formulas` (math OCR): `pip install -e ".[viewer,formulas]"`. This installs **optimum** with **ONNX Runtime**. The OCR model, **Pix2Text-MFR** (`breezedeus/pix2text-mfr`), is downloaded automatically from Hugging Face the first time it runs.

### Optional: categorizer

Needed only for `--categorize` and `python -m categorizer`:
1. Install **Ollama** (https://ollama.com/download) and download the model: `ollama pull qwen3:8b`.
2. `pip install -e ".[viewer,formulas,categorizer]"` (installs the `ollama` package and `openpyxl`).

## Usage

```bash
python -m extractor raw_data                  # all PDFs/EPUBs directly in a folder (subfolders ignored)
python -m extractor raw_data/book.pdf         # a single PDF (or .epub)
python -m extractor raw_data -o results       # custom output folder (created if missing)

python -m viewer                              # open the viewer in the browser (run it from the project folder: it reads exercises/)
python -m viewer --edit                       # same, plus checks by hand: unit, topic, class, statement, answer
# each exercise shows its type, MCQ (multiple choice) or FRQ (free response), and the left panel filters by it.
# Free-response items "(a) (b)..." or, in Section II, "A. B. C. ..." get a unit and topic each (menus right
# below each item). In the JSON, such a question also has "stem" (the shared introduction), "item_texts" and
# "item_explanations" ({"a": ..., "b": ...}, the same keys as "items" and "items_checked").
# exercises are shown 10 per page (◀ Previous / Next ▶): a whole Practice Test at once is too heavy for the browser
```

Folder names with spaces need quotes, e.g. `python -m extractor "raw_data/raw_source/AP Physics 1" -o "exercises/AP Physics 1"`.

Every extraction is also copied to `exercises/raw_exercises/`, whatever output folder you choose.

### Options

| Option | What it does |
|---|---|
| `-o FOLDER`, `--output FOLDER` | Output folder (default: `exercises`) |
| `--skip-existing` | Skip books that already have a `.json` in the output folder — useful to re-run only books that failed |
| `--refresh` | Replace a book's existing results with this run's extraction (hand checks from the viewer are kept). **Without it, existing results are kept as they are**: only what they lack is added — new fields (e.g. `question_type`), empty fields filled (e.g. an answer found now), new exercises. Existing values (including the extracted text) are never changed, and existing images are not replaced |
| `--pdf-mineru` | Scanned PDFs only: read the exercise pages with MinerU (see below) |
| `--pdf-mineru-all` | All PDFs (scanned and digital): read the exercise pages with MinerU |
| `--mineru-tier LEVEL` | MinerU quality: `flash`, `basic`, `standard` (default) or `advanced` (needs a GPU) |
| `--ocr` | OCR scanned PDFs before extracting them (see below) |
| `--epub-formulas` | EPUBs: replace inline formula images with text (see below) |
| `--categorize` | Add the AP unit and topic of each exercise (see below) |
| `--model NAME` | Ollama model for `--categorize` (default: `qwen3:8b`) |
| `--examples N` | `--categorize`: checked exercises shown to the model as examples for each exercise (default: 8; 0 = none) |
| `--format NAME` | Force a book format (see below; default: `auto`) |

Options can be combined, e.g. `--skip-existing --ocr`.

### Book formats (`--format`)

Publishers, and sometimes editions of the same book, lay out their exercises differently. Each layout is a **book format** in `src/extractor/formats.py`, with its own reading rules (how MinerU reads the pages, which table-of-contents titles are not exercises, and later how questions and options look). A fix for one layout stays in its format and cannot break the books of another one.

Which format a book uses (the log shows it: `📐 Format: standard (default)`):
1. `--format NAME`, if given;
2. the **"Format"** column of the `book_names` sheet in `raw_data/AP_Reference_Database.xlsx` (empty = automatic);
3. recognized automatically from the book's file name, for formats that have a name rule ("Barron's" → `barrons`);
4. recognized automatically from the first exercise pages, for formats that have a recognition rule;
5. otherwise `standard`.

| Format | Books |
|---|---|
| `standard` | Numbered questions ("12.") with lettered options ("(A)"): Princeton Review up to 2023 and the other books processed so far |
| `TPR-digital` | Digital-exam layout: each question is a card (number in a black box, "Mark for Review", options in boxes with circled letters Ⓐ–Ⓓ), often two columns: Princeton Review 2025+ (recognized automatically) |
| `barrons` | Barron's EPUBs (recognized from the file name) |

**`barrons`** (EPUBs):
- **Formulas** (`--epub-formulas`): from 2026 on, each formula image's alt text reads the formula aloud ("start fraction numerator 3 x squared minus 4 over denominator ... end fraction"). `spoken_math.py` turns it into LaTeX with fixed rules (about 80% of them); a description it can't translate with confidence, and an alt text like "Images" (2024, 2025), is not used: the image is read by Pix2Text-MFR (file names first), as for other EPUBs. A formula on its own line (not marked inline) is converted too, when its alt text translates completely (a description in lines, "Line 1: ... Line 2: equals ...", becomes an aligned equation if every line is an equation); figures (alt "Images") always stay images. A root or exponent without its closing words ("cube root of 2 x plus 5") is not guessed: the image goes to OCR.
- **Answers**: each test's "Answer Explanations" (untitled) belongs to the test just before it in the table of contents; answers are written "1.(A)Use...", may skip numbers and may start with the exam's name ("AB/BC 1.", "BC 5."); "Section II Free-Response" (no colon) starts part II. A question without an answer gets the one of the identical question (same text and options) of another test — the BC tests send to the AB answers ("Some questions on Diagnostic Tests AB and BC are identical").
- An "Answer Explanations" heading in the middle of a page: the questions above it on that page stay in the test.
- The "(Review Chapter 6)" notes at the end of the explanations are removed, with their brackets.
- "Questions 9 and 10. Use the following table..." starts a text shared by those questions: each of them gets it (the viewer's blue box), with its table or graph — like "Questions 5 and 6 refer to..." in other books.

**`TPR-digital`** (digital PDFs only), each tool where it works best:
- **Question pages** (the cards): read from the PDF's own text by `src/extractor/digital_reader.py` — "12. question" + "(A) option" lines, two-column pages left column first, graphs kept as images (an option's graph stays with its option), page headers, footers and "Mark for Review" dropped. Formulas that can be rebuilt with confidence from where each glyph is drawn become LaTeX (`pdf_math.py`: fractions, powers, limits under "lim", integral limits); any other formula (a root sign, an unknown symbol, a brace...) is cut out as a small image and read by **MinerU's math OCR**, which turns it into LaTeX. The results are cached in `<book folder>/.mineru_cache/<book>.formulas.json`, so after one run where MinerU is installed (e.g. RunPod), later runs anywhere reuse them; without MinerU and without cache, those formulas stay images.
- **Wording of the questions** (`card_statements.py`): MinerU also reads the question pages, and its text (better exponents, integrals and tables) replaces the one above, **only when both agree**: same digits, same letters, same number of figures. The statement and the options are checked apart. Question numbers, option letters and figures always come from the PDF. The run lists the questions that kept the PDF's text, all or in part: those are worth a look in the viewer.
- **Answer pages** (ordinary text full of formulas): read by **MinerU** (from its page cache when there is one; `--mineru-tier` sets the quality).
- "Grading Rubrics" sections are skipped. `--pdf-mineru` / `--pdf-mineru-all` are not needed for these books.

To support a new layout: add a format in `formats.py` and write its name in the "Format" column of the books that use it.

### OCR (`--ocr`)

- Only **scanned** PDFs are OCR'd; digital PDFs and EPUBs are never touched.
- The original file is kept unchanged. The OCR'd version is saved **next to it** with a tag: `Book.pdf` → `Book (OCR).pdf`.
- If a `(OCR)` version already exists, it is **reused** (no new OCR run) and the original is skipped, even without `--ocr`.
- Results keep the original name (`Book.json`), so `--skip-existing` works the same way. Books already extracted are skipped **before** OCR, so the slow step runs only when needed.
- OCR takes time (minutes per book) and its text can contain errors, especially in formulas.

### MinerU (`--pdf-mineru`, `--pdf-mineru-all`)

Better than `--ocr` for scanned books: MinerU reads the page images and gives formulas as LaTeX, tables as tables, and figures as images. MinerU's own "image analysis" (a guessed table of a graph, the words it read in a drawing, in `<details>` blocks) is turned off and removed: it is not in the book and is often wrong.

- With `--pdf-mineru`, only **scanned** PDFs are read with MinerU; digital PDFs and EPUBs are processed as usual.
- With `--pdf-mineru-all`, **digital** PDFs are read with MinerU too (from the page images), which gives formulas as LaTeX instead of flat text. EPUBs are never read with MinerU (use `--epub-formulas`).
- The book file is never modified.
- Only the pages of the exercise and answer sections (found with the table of contents) are read, not the whole book.
- MinerU always reads the page images, even if the scan has its own (often poor) text layer. It runs locally: the book is never uploaded.
- The result of each page is saved in `<book folder>/.mineru_cache/<book>.json`, so each page is read only once. Delete that file to read the book again.
- Quality level: `--mineru-tier` (`flash` → `basic` → `standard` → `advanced`; default `standard`). `advanced` uses the same models but works harder on each page; MinerU offers it only with a graphics card (GPU). The cache remembers the level of each page: pages read at a lower level than asked for are read again, the others are reused.
- If a `(OCR)` version of the book exists, it is ignored: the original scan is read.
- Speed is printed for each range of pages (seconds per page). The first run of a book can take a long time without a graphics card.

### Formulas (`--epub-formulas`)

Many EPUBs store small formulas (fractions, exponents…) as images, so their text is missing. With `--epub-formulas`, each **inline** formula image is replaced by text, taken from (in order):

1. the image's **alt text**, if it has one;
2. its **file name**, if it describes the formula (e.g. `…_40by3_r1.jpg` → `40/3`);
3. **math OCR** with Pix2Text-MFR, giving LaTeX (e.g. `$\frac{d^{2}y}{dx^{2}}$`). Formula vs. figure is decided by height: short images (up to 160 px) are treated as formulas, however wide.

- Figures and graphs are left alone; the original EPUB is never modified (a temporary copy is used).
- OCR results are cached in `<book folder>/.formula_cache/<book>.json`, so later runs are fast. The **first run is slow** (about 1–2 s per image; a book can have thousands).
- Every OCR result is checked before use (also results already in the cache): results that look wrong — unbalanced brackets, symbols that don't occur in AP math/physics (e.g. `\phantom`, unmatched `\rangle`) — are rejected and the image is left as is, because a wrong value is worse than a missing one. Tiny images (e.g. a small `4/3`) are stricter: only simple formulas are accepted.
- Before OCR, each formula image is centred on a white square with its proportions unchanged (the model resizes images to a square, so wide formulas would otherwise be distorted).
- OCR results are cached in `<book folder>/.formula_cache/<book>.pix2text.json`, so OCR runs only once per image. (The older `<book>.json` cache holds pix2tex results and is no longer used.)
- Without the OCR model installed, only steps 1 and 2 are used.

### Categorizer (`--categorize`)

Adds two fields to each exercise: `"unit"` (e.g. `"Unit 1: Limits and Continuity"`) and `"topic"` (e.g. `"1.2 Defining Limits and Using Limit Notation"`), from the official lists in `raw_data/AP_Reference_Database.xlsx`.

- The course is recognized from the book's folder name (e.g. `AP Calculus AB`), or else from the book name. If it isn't recognized, both fields stay empty.
- A local **Ollama** model (default `qwen3:8b`) gets the course's topic list and the exercise (question, options, start of the solution) and answers with a topic number. An answer that isn't an official topic is ignored: the fields stay `""`.
- **Examples from your checks:** the model has no memory, so for each exercise the prompt also includes the most similar exercises already checked by hand in the viewer (from every `.json` of the same course in the output folder and its subfolders), with their correct topic — and the model's earlier wrong answer, if any. Similarity is simple word matching. Number of examples: `--examples N` (default 8; 0 = none). The log shows how many were found: `🏷 Examples: 44 checked exercises found (1 book); 8 used per exercise`. The more exercises you check, the better the examples.
- **Free-response questions split into items** (a), (b), (c)… (e.g. Section II; see `src/extractor/items.py`): each item is also categorized on its own — the shared introduction + the item, with that item's part of the solution — and saved in `"items": {"a": {"unit": …, "topic": …}, …}` (about one model call per item). Items checked by hand in the viewer are not asked again, and every checked item is used as an example (introduction + item → its topic), like a checked exercise. `--evaluate` counts checked items too.
- **Only similar examples:** an example is shown only if its similarity to the exercise (word-match score from 0 to 1) is at least `--min-similarity` (default 0.2). If no checked exercise is similar enough, the prompt has no examples. The log shows how many questions had none.
- **Exercises already checked** (unit and topic) are not asked again: they keep the model's first answer, so it can still be compared with the right one.
- Answers are cached in `<output>/.categorizer_cache/<book>.json`, so each exercise is asked only once per model and set of examples (new checks → new examples → asked again).
- To categorize results that already exist, without extracting again:
  ```bash
  python -m categorizer "exercises/AP Calculus AB"            # every .json in that folder
  python -m categorizer "exercises/AP Calculus AB/book.json"  # one file
  python -m categorizer "exercises/AP Calculus AB" --force    # ask the model again
  python -m categorizer "exercises/AP Calculus AB" --evaluate # accuracy on the checked exercises
  ```
  `--evaluate` changes nothing: it asks the model about every exercise checked by hand — **without** showing it its own answer as an example — and prints how often it matches your check, e.g. `🧪 44 checked exercises: unit 29/44 (66%), topic 23/44 (52%)`. Use it to compare models (`--model`) or numbers of examples (`--examples`).
  The `.json` and `.txt` files are rewritten with the new fields.
- **Figure descriptions:** the text model can't see images, so each image is sent as `[figure]` — or as `[figure: <description>]` when a text file with the same name exists next to it (`book_images/p33_5.png` → `book_images/p33_5.txt`). The JSON is not changed. To write the missing descriptions with a local vision model:
  ```bash
  ollama pull qwen2.5vl:7b
  python -m categorizer.describe "exercises/AP Calculus AB"            # every .json in that folder
  python -m categorizer.describe "exercises/AP Calculus AB/book.json"  # one book
  ```
  Only images used by the exercises and with no `.txt` yet are described, so you can fix a description by hand (or delete it to have it written again). New descriptions change the prompts, so those exercises are asked again on the next run.
- If Ollama isn't running, the book is still saved, without categories.

### Exercise IDs

Every exercise gets an `"exercise_id"` (the first key of each exercise in the `.json`, also in the `.txt`): `<book ID>-<section ID>-<exercise code>`, e.g. `TPR22-01-IA05`.

- **Book ID**: sheet `book_names` of `raw_data/AP_Reference_Database.xlsx` (`Book ID` / `Book Name` = the book's file name without extension). A book not listed gets an ID made from its file name (`2027 - Barron's - …` → `BAR27`).
- **Section ID**: sheet `book_sections` (`Book ID` / `Book Name` / `Section ID` / `Section title`), matched by section title. A section not listed gets its position in the book (`01`, `02`…).
- **Exercise code**: section and part of the exam plus the number, because numbering restarts in each section of a practice test: SECTION I, Part A #5 → `IA05`; SECTION II, Part B #3 → `IIB03`; no part → `05`.

IDs are written whenever a `.json` is saved (extractor, categorizer); for older files the viewer works them out on the fly.

### Checking exercises by hand (`python -m viewer --edit`)

In edit mode, each exercise shows, from the top: **Exercise class (checked)**; the LLM's unit next to **Unit (checked)**; the LLM's topic with **Topic (checked)** below it; the **Problem statement** check right above the statement; the **Answer** and **Explanation** checks inside the "Show answer" box, each right above what it checks; and, in a frame below it, the review details: **Figures / tables** (Not checked / OK / Error), **Primary defect** (OK, Figure / table, Formatting, Math notation), **Severity** (OK, Minor / Major / Critical), **Category exception** (OK, Ambiguous, Out of scope, Blocked, Curriculum mismatch) and **Notes / source page** — the same fields as in the review table. The frame's own **✔ All OK** sets Figures / tables, Primary defect, Severity and Category exception to OK (the notes are kept). (The 🏷 line with unit, topic and class is shown only outside edit mode.)

- **Unit (checked)** and **Topic (checked)**: menus with the official units and topics of the book's course (from `raw_data/AP_Reference_Database.xlsx`) plus **Undefined** (fits no unit/topic). The **✔** next to each menu copies the LLM's value into it. **The topic decides the unit:** the Topic menu lists all topics, and choosing a topic (or its ✔) sets **Unit (checked)** to that topic's unit.
- **Questions split into items** (a), (b), (c)… (free response, e.g. Section II): the items are found in the question text (sub-items (i), (ii)… stay inside their item). These questions have **no** whole-question Unit/Topic menus; instead, **below the statement**, each item has one line with its **Unit** and **Topic** menus and a **✔** that accepts the categorizer's topic for the item (shown in gray below the line, from `"items"`). The topic decides the unit (choosing a topic sets the unit); choosing a unit narrows the topic list (and clears a topic of another unit). Saved in `"items_checked": {"a": {"unit_checked": …, "topic_checked": …}, …}` (kept when the extractor or categorizer runs again). **✔ All OK** does not set units or topics for these questions.
- **Exercise class (checked)**: **Practice Test Exercise** or **Topic Exercise**, with a **✔** that copies the automatic class. The extractor sets the class (`"exercise_class"`) from the section title: sections named "Practice Test", "Practice Exam", "Diagnostic Test", "Sample Exam"… are practice tests, all others topic exercises. The sidebar has an **Exercise class** filter (next to Part).
- **Display:** options are always shown in order (A), (B), (C), (D); in answers, a thin grey line separates the parts (a), (b), (c)… (sub-items (i), (ii)… stay inside their part); text right after a table is shown as normal text, also when it was joined to the table's last row.
- **✔ All OK** (top right of each exercise): one click when everything is right — the categorizer's unit and topic and the automatic class become the checked values, and the statement, answer, explanation and figures / tables are set to OK.
- **Problem statement**, **Answer** and **Explanation** checks: a menu each with *Not checked* (default) / *OK* / *Error (extraction)* / *Error (source)* — whether a mistake comes from the extractor or from the book itself. On an error, edit boxes open, filled with the extracted text (statement: context, question, choices; answer: correct option; explanation: the explanation) with a **💾 Save** button. After **💾 Save** the boxes close and the viewer shows the corrected version, rendered like any other exercise; the check menu then reads *Error (…) · corrected ✓*, and a **📄 Show the original…** switch shows the text as extracted. To change a saved correction, choose an error in the menu again (even the same one): the boxes reopen with the saved correction. The extracted text stays in the `.json` (`"statement_fixed"`, `"answer_fixed"`, `"explanation_fixed"` hold the corrections).

Fields saved in the `.json` (and shown in the `.txt`): `"unit_checked"`, `"topic_checked"`, `"exercise_class_checked"`, `"statement_check"`, `"answer_check"`, `"statement_fixed"` / `"answer_fixed"`, and the review table's `"explanation_check"`, `"figures_check"`, `"defect"`, `"severity"`, `"category_exception"`, `"review_notes"`. The extracted text itself is never changed: the corrected version is stored only while its check is an error (setting the check back to OK or Not checked removes it).

**📋 Review table** (edit mode only; a switch at the top of the page chooses **📖 Exercises** or **📋 Review table**): one row per exercise of the selected book, with the columns of the `exercise_review` sheet of the validation workbook (`AP_Exercise_Validation_Populated.xlsx`), except Exercise ID, Book ID and JSON page, plus **Unit status**, **Topic status** and **Items checked** (questions split into items: how many items have a checked topic, e.g. "3 of 5"). Ticking **Go** (first column) switches to 📖 Exercises, in the same browser tab, showing that exercise ("Show the whole section" goes back to the full section). "Section title" to "Answer image refs" come from the JSON (read-only). **Unit status** / **Topic status** (read-only) show the checks made in the exercise view: *OK* (checked value = the LLM's), *Error* (another value, or Undefined) or *Not checked*. Editable here or in the exercise view (the same fields, saved at once into the `.json`): **Statement status** / **Answer status** / **Explanation status** / **Figures / tables status**, **Primary defect**, **Severity**, **Notes / source page** and **Category exception** (`"defect"`, `"severity"`, `"review_notes"`, `"category_exception"`). The information columns (section, part, number, type, answer/explanation present, image counts) are **soft teal**. **Extraction review status** is computed as in the workbook: Not started / In progress / Needs detail / Reviewed. **🔎 Filters** (above the table) works like Excel's filters: choose columns in *Filter by column*, then the values to show in each one (empty = all).

These fields are only ever set by hand: the extractor and the categorizer never change them, and when they rewrite a `.json` they keep them (matched by section, part and exercise number).

### Figures

Images in the exercise pages are saved as PNG files in `<output>/<book>_images/` and listed in each exercise's `"images"` field (paths relative to the `.json`); the viewer shows each one where it appears in the text (marked `[[IMG:id]]` in the text), or under the question for figures placed before it.

- A figure is attached to the exercise whose text it appears in, or — if it appears after an exercise's answer options — to the **next** exercise (figures usually come right before their question, "…in the figure above"). Figures inside a shared-context block ("Questions 5 and 6 refer to…") go to all those questions.
- Images inside **explanations** are saved too (`"explanation_images"`) and shown in the explanation at the place where they appear in the book — e.g. formula lines that formula OCR could not convert.
- Small images are ignored (in questions: under 20 × 15 pt; in explanations: under 20 × 15 pt), as are full-page scan backgrounds.
- When the same figure appears twice in a row (EPUBs often contain two sizes), only one copy is kept — the larger one, unless it is cut by the page edge.

### Errors

A book that cannot be processed (e.g. a damaged file) is reported with the reason and skipped; the remaining books are still processed. A summary at the end lists extracted, skipped and failed books.

## Known limitations

- Formulas that are images are missing as text unless `--epub-formulas` converts them (EPUBs only). Figures are saved as images, but a figure could occasionally be attached to the wrong exercise.
- **Books without a table of contents (bookmarks) are not supported yet** — this includes most scanned books, even after OCR.
- Formula OCR (`--epub-formulas`) can misread formulas, especially very small ones; it currently works for EPUBs only.
- OCR text can be inaccurate: formulas are usually garbled, and misread question numbers (e.g. "1." read as "lL") can cause missing exercises or answers.
- Scanned PDFs without `--pdf-mineru` or `--ocr` are skipped; scans that already have an OCR text layer are processed with a warning.
- EPUB page numbers come from PyMuPDF's layout, so they don't match a printed edition.
