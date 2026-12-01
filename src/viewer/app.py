"""Streamlit app to browse extracted exercises.

Run from the repository root:
    python -m viewer
or:
    streamlit run src/viewer/app.py
"""

import re
from pathlib import Path

import streamlit as st

from viewer.loader import filter_exercises, find_books, load_sections

st.set_page_config(page_title="Exercise Viewer", page_icon="📘", layout="wide")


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


def with_step_lines(markdown_text: str) -> str:
    """Start each "Step N:" of an explanation on its own line, in bold."""
    return STEP.sub(lambda m: f"\n\n**{m.group(1)}**", markdown_text).strip()


IMAGE_MARKER = re.compile(r"\[\[IMG:([\w.-]+)\]\]")


def show_image(image_path: Path) -> None:
    if image_path.is_file():
        st.image(str(image_path))
    else:
        st.caption(f"(image not found: {image_path.name})")


def show_explanation(text: str, images: list[str], base: Path) -> None:
    """Show the explanation with each image where its [[IMG:id]] marker is in the text."""
    by_id = {Path(image).stem: image for image in images}
    shown = set()
    chunks = IMAGE_MARKER.split(text)      # text, id, text, id, ...
    for i, chunk in enumerate(chunks):
        if i % 2:
            if chunk in by_id:
                show_image(base / by_id[chunk])
                shown.add(chunk)
        elif chunk.strip():
            st.markdown(with_step_lines(as_markdown(chunk.strip())))
    for image_id, image in by_id.items():  # images without a marker (older JSON files): at the end
        if image_id not in shown:
            show_image(base / image)


# --- Sidebar: choose file, section and filters --------------------------------
st.sidebar.title("📘 Exercise Viewer")

folder = Path(st.sidebar.text_input("Output folder", value="exercises"))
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

book_subject, json_path = st.sidebar.selectbox(
    "Book",
    choices,
    format_func=lambda c: f"{c[0]} / {c[1].stem}" if subject == ALL else c[1].stem,
)
sections = load_sections(json_path)
if not sections:
    st.warning(f"`{json_path.name}` has no exercise sections.")
    st.stop()

section_titles = [f"{s['title']} ({len(s['exercises'])})" for s in sections]
section_index = st.sidebar.selectbox("Section", range(len(sections)), format_func=lambda i: section_titles[i])
section = sections[section_index]

parts = sorted({ex["part"] for ex in section["exercises"] if ex.get("part")})
part = st.sidebar.selectbox("Part", ["All", *parts]) if parts else "All"
search = st.sidebar.text_input("Search text")

# --- Overview -----------------------------------------------------------------
st.title(section["title"])
st.caption(f"{book_subject} · {json_path.stem} · pages {section['start_page']}–{section['end_page']}")

total = sum(len(s["exercises"]) for s in sections)
col1, col2, col3 = st.columns(3)
col1.metric("Exercises in this section", len(section["exercises"]))
col2.metric("Exercises in this book", total)
col3.metric("Sections in this book", len(sections))

# --- Exercises ----------------------------------------------------------------
exercises = filter_exercises(section["exercises"], None if part == "All" else part, search)
st.write(f"Showing **{len(exercises)}** exercise(s)")

current_part = None
for ex in exercises:
    if ex.get("part") and ex["part"] != current_part:
        current_part = ex["part"]
        st.subheader(current_part)

    with st.container(border=True):
        st.markdown(f"**{ex['number']}.** &nbsp; <span style='color:gray'>page {ex['page']}</span>", unsafe_allow_html=True)
        if ex.get("context"):
            st.info(as_markdown(ex["context"]))
        st.markdown(as_markdown(ex["text"]) or "_(no text — probably an image in the PDF)_")
        for image in ex.get("images", []):
            image_path = json_path.parent / image
            if image_path.is_file():
                st.image(str(image_path))
            else:
                st.caption(f"(image not found: {image})")
        for letter, choice in ex.get("choices", {}).items():
            st.markdown(f"**({letter})** {as_markdown(choice) or '_(image)_'}")
        if ex.get("answer") or ex.get("explanation"):
            with st.expander("Show answer"):
                if ex.get("answer"):
                    st.success(f"Answer: ({ex['answer']})")
                show_explanation(ex.get("explanation", ""), ex.get("explanation_images", []), json_path.parent)

# --- Raw JSON (useful for debugging the extractor) -----------------------------
with st.expander("Show raw JSON for this section"):
    st.json(section, expanded=False)
