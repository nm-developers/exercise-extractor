"""Streamlit app to browse extracted exercises.

Run from the repository root:
    python -m viewer
or:
    streamlit run src/viewer/app.py
"""

from pathlib import Path

import streamlit as st

from viewer.loader import filter_exercises, find_books, load_sections

st.set_page_config(page_title="Exercise Viewer", page_icon="📘", layout="wide")


def as_markdown(text: str) -> str:
    """Make plain text safe for Markdown: keep line breaks, don't treat $ as LaTeX."""
    return text.replace("$", r"\$").replace("\n", "  \n")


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
        for letter, choice in ex.get("choices", {}).items():
            st.markdown(f"**({letter})** {as_markdown(choice) or '_(image)_'}")
        if ex.get("answer") or ex.get("explanation"):
            with st.expander("Show answer"):
                if ex.get("answer"):
                    st.success(f"Answer: ({ex['answer']})")
                if ex.get("explanation"):
                    st.markdown(as_markdown(ex["explanation"]))

# --- Raw JSON (useful for debugging the extractor) -----------------------------
with st.expander("Show raw JSON for this section"):
    st.json(section, expanded=False)
