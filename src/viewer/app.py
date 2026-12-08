"""Streamlit app to browse extracted exercises.

Run from the repository root:
    python -m viewer
or:
    streamlit run src/viewer/app.py
"""

import re
from pathlib import Path

import streamlit as st
from PIL import Image

from viewer.loader import UNCATEGORIZED, filter_exercises, find_books, load_sections, topic_of, unit_of

st.set_page_config(page_title="Exercise Viewer", page_icon="📘", layout="wide")

# Sidebar: wider, and in the open drop-down lists long names (book titles, topics) wrap onto several
# lines instead of being cut. (The selected value can't wrap, so the full book name is also shown below it.)
st.markdown("""<style>
[data-testid="stSidebar"] { width: 420px !important; min-width: 420px !important; }
[role="listbox"] [role="option"] { height: auto !important; min-height: 40px; padding-top: 6px; padding-bottom: 6px; }
[role="listbox"] [role="option"] > div { white-space: normal !important; overflow: visible !important;
    text-overflow: clip !important; }
/* less empty space at the top of the sidebar and between its menus: less scrolling */
[data-testid="stSidebarHeader"] { height: 2rem !important; padding-top: 0.5rem !important; padding-bottom: 0 !important; }
[data-testid="stSidebarUserContent"] { padding-top: 0 !important; }
[data-testid="stSidebarUserContent"] [data-testid="stVerticalBlock"] { gap: 0.4rem !important; }
[data-testid="stSidebarUserContent"] h1 { padding-top: 0 !important; padding-bottom: 0.8rem !important; font-size: 1.5rem !important; }
</style>""", unsafe_allow_html=True)

OUTPUT_FOLDER = Path("exercises")   # where the extractor saves its results (run the viewer from the project folder)
PRACTICE_TEST = re.compile(r"practice (test|exam)|diagnostic test", re.IGNORECASE)


# "$...$" whose content looks like LaTeX (from formula OCR), e.g. "$\frac{40}{3}$".
LATEX_SPAN = re.compile(r"\$([^$\n]+)\$")
LATEX_HINT = re.compile(r"[\\^_{}]")


def as_markdown(text: str) -> str:
    """Make extracted text safe for Markdown, keeping line breaks.

    LaTeX formulas between $...$ are kept so Streamlit renders them as real formulas;
    any other "$" (e.g. "$5") is escaped so it is shown as a plain dollar sign.
    """
    parts, last = [], 0
    for m in LATEX_SPAN.finditer(text):
        if not LATEX_HINT.search(m.group(1)):
            continue
        parts.append(text[last:m.start()].replace("$", r"\$"))
        parts.append(f"${m.group(1).strip()}$")
        last = m.end()
    parts.append(text[last:].replace("$", r"\$"))
    return "".join(parts).replace("\n", "  \n")


STEP = re.compile(r"\s*\b(Step\s+\d+\s*:)")


PART_LABEL = re.compile(r"(?m)^\(([a-z])\)")


def with_part_labels(markdown_text: str) -> str:
    """Parts of a question, "(a)", "(b)"... at the start of a line, in bold."""
    return PART_LABEL.sub(r"**(\1)**", markdown_text)


def with_step_lines(markdown_text: str) -> str:
    """Start each "Step N:" of an explanation on its own line, in bold."""
    return STEP.sub(lambda m: f"\n\n**{m.group(1)}**", markdown_text).strip()


IMAGE_MARKER = re.compile(r"\[\[IMG:([\w.-]+)\]\]")


DISPLAY_DPI = 150   # images are shown at their size in the book, as if rendered at this resolution


def display_width(image_path: Path) -> int | None:
    """Width in pixels matching the image's size in the book (saved as the PNG's dpi)."""
    try:
        with Image.open(image_path) as im:
            dpi = im.info.get("dpi", (0, 0))[0]
            return round(im.width * DISPLAY_DPI / dpi) if dpi else None
    except Exception:
        return None


def show_image(image_path: Path) -> None:
    if image_path.is_file():
        width = display_width(image_path)
        if width:
            st.image(str(image_path), width=width)
        else:
            st.image(str(image_path))
    else:
        st.caption(f"(image not found: {image_path.name})")


def show_with_images(text: str, images: list[str], base: Path, steps: bool = False,
                     elsewhere: str = "") -> None:
    """Show a question, option or explanation with each image where its [[IMG:id]] marker is.
    Images with no marker in `text` or `elsewhere` (figures placed before the question, older
    JSON files) go at the end."""
    by_id = {Path(image).stem: image for image in images}
    chunks = IMAGE_MARKER.split(text)      # text, id, text, id, ...
    for i, chunk in enumerate(chunks):
        if i % 2:
            if chunk in by_id:
                show_image(base / by_id[chunk])
        elif chunk.strip():
            markdown_text = with_part_labels(as_markdown(chunk.strip()))
            st.markdown(with_step_lines(markdown_text) if steps else markdown_text)
    marked = set(IMAGE_MARKER.findall(text + " " + elsewhere))
    for image_id, image in by_id.items():
        if image_id not in marked:
            show_image(base / image)


# --- Sidebar: choose file, section and filters --------------------------------
st.sidebar.title("📘 Exercise Viewer")

folder = OUTPUT_FOLDER
books_by_subject = find_books(folder)
if not books_by_subject:
    st.warning(f"No JSON files found in `{folder}/` or its subfolders. Run the extractor first.")
    st.stop()

ALL = "All subjects"
subject = st.sidebar.selectbox("Subject", [ALL, *books_by_subject])
if subject == ALL:
    choices = [(s, p) for s, paths in books_by_subject.items() for p in paths]
else:
    choices = [(subject, p) for p in books_by_subject[subject]]

book_subject, json_path = st.sidebar.selectbox("Book", choices, format_func=lambda c: c[1].stem)
st.sidebar.caption(json_path.stem)          # the full name (long names are cut in the box above)
sections = load_sections(json_path)
if not sections:
    st.warning(f"`{json_path.name}` has no exercise sections.")
    st.stop()

kind = st.sidebar.selectbox("Exercises", ["All sections", "Practice tests only"])
shown = [i for i, s in enumerate(sections) if kind == "All sections" or PRACTICE_TEST.search(s["title"])]
if not shown:
    st.warning("This book has no practice test sections.")
    st.stop()

section_titles = [f"{s['title']} ({len(s['exercises'])})" for s in sections]
column1, column2 = st.sidebar.columns(2)
section_index = column1.selectbox("Section", shown, format_func=lambda i: section_titles[i])
section = sections[section_index]

parts = sorted({ex["part"] for ex in section["exercises"] if ex.get("part")})
part = column2.selectbox("Part", ["All", *parts]) if parts else column2.selectbox("Part", ["All"], disabled=True)


def _ordered(names: set[str]) -> list[str]:
    """Units/topics in course order ("Unit 2" before "Unit 10", "1.2" before "1.10"); Uncategorized last."""
    numbers = lambda name: [int(n) for n in re.findall(r"\d+", name.split(":")[0])] or [0]
    return sorted(names - {UNCATEGORIZED}, key=numbers) + ([UNCATEGORIZED] if UNCATEGORIZED in names else [])


unit = st.sidebar.selectbox("Unit", ["All", *_ordered({unit_of(ex) for ex in section["exercises"]})])
topics = {topic_of(ex) for ex in section["exercises"] if unit == "All" or unit_of(ex) == unit}
topic = st.sidebar.selectbox("Topic", ["All", *_ordered(topics)])

# --- Overview -----------------------------------------------------------------
st.title(section["title"])
st.caption(f"{book_subject} · {json_path.stem} · pages {section['start_page']}–{section['end_page']}")

total = sum(len(s["exercises"]) for s in sections)
col1, col2, col3 = st.columns(3)
col1.metric("Exercises in this section", len(section["exercises"]))
col2.metric("Exercises in this book", total)
col3.metric("Sections in this book", len(sections))

# --- Exercises ----------------------------------------------------------------
exercises = filter_exercises(section["exercises"], None if part == "All" else part,
                             unit=None if unit == "All" else unit, topic=None if topic == "All" else topic)
st.write(f"Showing **{len(exercises)}** exercise(s)")

current_part = None
for ex in exercises:
    if ex.get("part") and ex["part"] != current_part:
        current_part = ex["part"]
        st.subheader(current_part)

    with st.container(border=True):
        st.markdown(f"**{ex['number']}.** &nbsp; <span style='color:gray'>page {ex['page']}</span>", unsafe_allow_html=True)
        st.caption(f"🏷 {unit_of(ex)} · {topic_of(ex)}" if ex.get("topic") else f"🏷 {UNCATEGORIZED}")
        if ex.get("context"):
            st.info(as_markdown(ex["context"]))
        if ex["text"].strip() or ex.get("images"):
            show_with_images(ex["text"], ex.get("images", []), json_path.parent,
                             elsewhere=" ".join(ex.get("choices", {}).values()))
        else:
            st.markdown("_(no text — probably an image in the PDF)_")
        for letter, choice in ex.get("choices", {}).items():
            if IMAGE_MARKER.search(choice):
                marked_images = [i for i in ex.get("images", []) if f"[[IMG:{Path(i).stem}]]" in choice]
                show_with_images(f"**({letter})** {choice}", marked_images, json_path.parent)
            else:
                st.markdown(f"**({letter})** {as_markdown(choice) or '_(image)_'}")
        if ex.get("answer") or ex.get("explanation"):
            with st.expander("Show answer"):
                if ex.get("answer"):
                    st.success(f"Answer: ({ex['answer']})")
                show_with_images(ex.get("explanation", ""), ex.get("explanation_images", []), json_path.parent,
                                 steps=True)

# --- Raw JSON (useful for debugging the extractor) -----------------------------
with st.expander("Show raw JSON for this section"):
    st.json(section, expanded=False)
