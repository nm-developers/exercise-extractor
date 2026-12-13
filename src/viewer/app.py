"""Streamlit app to browse extracted exercises.

Run from the repository root:
    python -m viewer
or:
    streamlit run src/viewer/app.py
"""

import json
import re
import sys
from pathlib import Path

import streamlit as st
from PIL import Image

from extractor.models import PRACTICE_TEST_CLASS, TOPIC_CLASS
from viewer.loader import UNCATEGORIZED, class_of, filter_exercises, find_books, load_sections, topic_of, unit_of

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

EDIT = "--edit" in sys.argv[1:]     # python -m viewer --edit: check unit, topic, class, statement and answer by hand
NOT_CHECKED = "(not checked)"
OUTPUT_FOLDER = Path("exercises")   # where the extractor saves its results (run the viewer from the project folder)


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
        if not (LATEX_HINT.search(m.group(1)) or _looks_like_math(m, text)):
            continue
        parts.append(text[last:m.start()].replace("$", r"\$"))
        parts.append(f"${m.group(1).strip()}$")
        last = m.end()
    parts.append(text[last:].replace("$", r"\$"))
    markdown_text = "".join(parts).replace("\n", "  \n")
    # A table (rows "| a | b |", from MinerU) needs an empty line before it.
    return TABLE_START.sub("\n\n", markdown_text)


TABLE_START = re.compile(r"  \n(?=\|.*\|\s*\n\|\s*-{3})")


def _looks_like_math(m: re.Match, text: str) -> bool:
    """"$x$", "$f(c) = 0$" (MinerU) are formulas too, but "$5 and $10" is money: like Pandoc, the
    content must not start or end with a space, and no digit may follow the closing "$"."""
    content, after = m.group(1), text[m.end():m.end() + 1]
    return content[0] != " " and content[-1] != " " and not after.isdigit() and not re.fullmatch(r"[\d.,]+", content)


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


# --- Edit mode: checks made by hand ----------------------------------------------
# Unit, topic and class: a "(checked)" menu plus a ✔ button that copies the automatic value.
# Statement and answer: a check (OK / Error (extraction) / Error (source)); on an error, the corrected
# version can be typed in and is saved separately (the extracted text is never changed).
# Widget keys include the current saved value, so a menu always shows what is saved.
UNDEFINED = "Undefined"
CHECKS = ["Not checked", "OK", "Error (extraction)", "Error (source)"]
ERRORS = CHECKS[2:]
CHOICE_LINE = re.compile(r"^\(([A-Z])\)\s*(.*)$")


@st.cache_resource
def _courses():
    """Official units and topics (raw_data/AP_Reference_Database.xlsx); None if it can't be read."""
    try:
        from categorizer.reference import DEFAULT_REFERENCE, load_courses
        return load_courses(DEFAULT_REFERENCE)
    except Exception as error:                      # missing file, openpyxl not installed...
        return error


def _save(json_path: Path, sections: list[dict]) -> None:
    """Write the checked values to the book's .json (and refresh its .txt)."""
    json_path.write_text(json.dumps(sections, ensure_ascii=False, indent=2), encoding="utf-8")
    try:
        from extractor import exporter
        exporter.save_txt(exporter.load_sections(json_path), json_path.with_suffix(".txt"))
    except Exception:
        pass                                         # the .txt is only a convenience


def _unit_of_topic(course, topic_label: str) -> str:
    return next((t.unit for t in course.topics.values() if t.label == topic_label), "")


def _real(value: str) -> bool:
    return bool(value) and value != UNDEFINED


def _on_unit(json_path, sections, ex, widget, course):
    value = st.session_state[widget]
    ex["unit_checked"] = "" if value == NOT_CHECKED else value
    topic = ex.get("topic_checked", "")
    if _real(topic) and _real(ex["unit_checked"]) and _unit_of_topic(course, topic) != ex["unit_checked"]:
        ex["topic_checked"] = ""                     # the topic belongs to another unit
    _save(json_path, sections)


def _on_topic(json_path, sections, ex, widget, course):
    value = st.session_state[widget]
    ex["topic_checked"] = "" if value == NOT_CHECKED else value
    if _real(ex["topic_checked"]) and not ex.get("unit_checked"):
        ex["unit_checked"] = _unit_of_topic(course, ex["topic_checked"])
    _save(json_path, sections)


def _on_class(json_path, sections, ex, widget):
    value = st.session_state[widget]
    ex["exercise_class_checked"] = "" if value == NOT_CHECKED else value
    _save(json_path, sections)


def _on_accept(json_path, sections, ex, what, section_title):
    """✔: the automatic value is right — copy it into the checked field."""
    if what == "unit":
        ex["unit_checked"] = ex.get("unit", "")
    elif what == "topic":
        ex["topic_checked"] = ex.get("topic", "")
        if not ex.get("unit_checked"):
            ex["unit_checked"] = ex.get("unit", "")
    else:
        ex["exercise_class_checked"] = class_of({"exercise_class": ex.get("exercise_class")}, section_title)
    _save(json_path, sections)


def _on_check(json_path, sections, ex, kind, widget):
    """Statement or answer check. An error starts the corrected version from the extracted text;
    OK / Not checked removes it (the corrected field is filled only when there is an error)."""
    value = st.session_state[widget]
    ex[f"{kind}_check"] = "" if value == CHECKS[0] else value
    if value in ERRORS:
        if not ex.get(f"{kind}_fixed"):
            ex[f"{kind}_fixed"] = (
                {"context": ex.get("context", ""), "text": ex.get("text", ""), "choices": dict(ex.get("choices", {}))}
                if kind == "statement" else {"answer": ex.get("answer", ""), "explanation": ex.get("explanation", "")})
    else:
        ex[f"{kind}_fixed"] = {}
    _save(json_path, sections)


def _on_all_ok(json_path, sections, ex, section_title):
    """✔ All OK: the automatic unit, topic and class are right, and the statement and answer are correct."""
    if ex.get("unit"):
        ex["unit_checked"] = ex["unit"]
    if ex.get("topic"):
        ex["topic_checked"] = ex["topic"]
    ex["exercise_class_checked"] = class_of({"exercise_class": ex.get("exercise_class")}, section_title)
    for kind in ("statement", "answer"):
        ex[f"{kind}_check"], ex[f"{kind}_fixed"] = "OK", {}
    _save(json_path, sections)


def _button(column, label_help, key, on_click, args, disabled=False):
    column.markdown("<div style='height:1.75rem'></div>", unsafe_allow_html=True)
    column.button("✔", key=key, help=label_help, disabled=disabled, on_click=on_click, args=args)


def show_check_menus(ex: dict, key: str, course, json_path: Path, sections: list[dict], section_title: str) -> None:
    """Unit, topic and class menus with their ✔ buttons, and the statement check."""
    units = list(dict.fromkeys(t.unit for t in course.topics.values()))
    unit_now = ex.get("unit_checked", "")
    topics = [t.label for t in course.topics.values() if not _real(unit_now) or t.unit == unit_now]
    column1, column2, column3, column4 = st.columns([4, 0.7, 6, 0.7])

    options = [NOT_CHECKED, UNDEFINED, *units]
    widget = f"unit|{key}|{unit_now}"
    column1.selectbox("Unit (checked)", options, index=options.index(unit_now) if unit_now in options else 0,
                      key=widget, on_change=_on_unit, args=(json_path, sections, ex, widget, course))
    _button(column2, "The categorizer's unit is right", f"ok_unit|{key}", _on_accept,
            (json_path, sections, ex, "unit", section_title), disabled=not ex.get("unit"))

    topic_now = ex.get("topic_checked", "")
    options = [NOT_CHECKED, UNDEFINED, *topics]
    widget = f"topic|{key}|{unit_now}|{topic_now}"
    column3.selectbox("Topic (checked)", options, index=options.index(topic_now) if topic_now in options else 0,
                      key=widget, on_change=_on_topic, args=(json_path, sections, ex, widget, course))
    _button(column4, "The categorizer's topic is right", f"ok_topic|{key}", _on_accept,
            (json_path, sections, ex, "topic", section_title), disabled=not ex.get("topic"))

    column1, column2, column3, _ = st.columns([4, 0.7, 3, 3.7])
    class_now = ex.get("exercise_class_checked", "")
    options = [NOT_CHECKED, PRACTICE_TEST_CLASS, TOPIC_CLASS]
    widget = f"class|{key}|{class_now}"
    column1.selectbox("Exercise class (checked)", options,
                      index=options.index(class_now) if class_now in options else 0,
                      key=widget, on_change=_on_class, args=(json_path, sections, ex, widget))
    _button(column2, "The automatic class is right", f"ok_class|{key}", _on_accept,
            (json_path, sections, ex, "class", section_title))
    show_check(column3, ex, key, "statement", "Problem statement", json_path, sections)


def show_check(container, ex: dict, key: str, kind: str, label: str, json_path: Path, sections: list[dict]) -> None:
    now = ex.get(f"{kind}_check", "") or CHECKS[0]
    widget = f"{kind}|{key}|{now}"
    container.selectbox(label, CHECKS, index=CHECKS.index(now) if now in CHECKS else 0,
                        key=widget, on_change=_on_check, args=(json_path, sections, ex, kind, widget))


def show_statement_editor(ex: dict, key: str, json_path: Path, sections: list[dict]) -> None:
    """Edit boxes for the corrected statement (only when its check is an error)."""
    fixed = ex.get("statement_fixed") or {}
    with st.form(f"fix_statement|{key}"):
        st.caption(f"✏️ Corrected statement — {ex['statement_check']}")
        context = st.text_area("Context (shared text; may be empty)", fixed.get("context", ""))
        text = st.text_area("Question", fixed.get("text", ""), height=150)
        choices = st.text_area("Choices — one per line: (A) ...", height=130,
                               value="\n".join(f"({k}) {v}" for k, v in fixed.get("choices", {}).items()))
        if st.form_submit_button("💾 Save"):
            parsed = {}
            for line in choices.splitlines():
                if m := CHOICE_LINE.match(line.strip()):
                    parsed[m.group(1)] = m.group(2)
                elif line.strip() and parsed:            # a continuation line of the previous choice
                    last = list(parsed)[-1]
                    parsed[last] += " " + line.strip()
            ex["statement_fixed"] = {"context": context, "text": text, "choices": parsed}
            _save(json_path, sections)
            st.success("Saved.")


def show_answer_editor(ex: dict, key: str, json_path: Path, sections: list[dict]) -> None:
    """Edit boxes for the corrected answer (only when its check is an error)."""
    fixed = ex.get("answer_fixed") or {}
    with st.form(f"fix_answer|{key}"):
        st.caption(f"✏️ Corrected answer — {ex['answer_check']}")
        answer = st.text_input("Correct option (e.g. B; empty for free response)", fixed.get("answer", ""))
        explanation = st.text_area("Explanation", fixed.get("explanation", ""), height=200)
        if st.form_submit_button("💾 Save"):
            ex["answer_fixed"] = {"answer": answer.strip().upper(), "explanation": explanation}
            _save(json_path, sections)
            st.success("Saved.")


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
course = None
if EDIT:
    courses = _courses()
    if isinstance(courses, Exception):
        st.sidebar.error(f"Edit mode off: can't read the AP reference database ({courses}).")
    else:
        from categorizer.reference import find_course
        course = find_course(courses, book_subject, json_path.stem)
        if course is None:
            st.sidebar.warning("Edit mode: the course of this book wasn't recognized.")
        else:
            st.sidebar.success(f"✏️ Edit mode — {course.name}")
if not sections:
    st.warning(f"`{json_path.name}` has no exercise sections.")
    st.stop()

section_titles = [f"{s['title']} ({len(s['exercises'])})" for s in sections]
column1, column2 = st.sidebar.columns(2)
section_index = column1.selectbox("Section", range(len(sections)), format_func=lambda i: section_titles[i])
section = sections[section_index]

parts = sorted({ex["part"] for ex in section["exercises"] if ex.get("part")})
part = column2.selectbox("Part", ["All", *parts]) if parts else column2.selectbox("Part", ["All"], disabled=True)


def _ordered(names: set[str]) -> list[str]:
    """Units/topics in course order ("Unit 2" before "Unit 10", "1.2" before "1.10"); Uncategorized last."""
    numbers = lambda name: [int(n) for n in re.findall(r"\d+", name.split(":")[0])] or [0]
    return sorted(names - {UNCATEGORIZED}, key=numbers) + ([UNCATEGORIZED] if UNCATEGORIZED in names else [])


exercise_class = st.sidebar.selectbox("Exercise class", ["All", PRACTICE_TEST_CLASS, TOPIC_CLASS])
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
                             unit=None if unit == "All" else unit, topic=None if topic == "All" else topic,
                             exercise_class=None if exercise_class == "All" else exercise_class,
                             section_title=section["title"])
st.write(f"Showing **{len(exercises)}** exercise(s)")

current_part = None
for ex in exercises:
    if ex.get("part") and ex["part"] != current_part:
        current_part = ex["part"]
        st.subheader(current_part)

    with st.container(border=True):
        key = f"{json_path.stem}|{section_index}|{next(i for i, e in enumerate(section['exercises']) if e is ex)}"
        header, corner = st.columns([10, 1.4]) if course is not None else (st.container(), None)
        header.markdown(f"**{ex['number']}.** &nbsp; <span style='color:gray'>page {ex['page']}</span>",
                        unsafe_allow_html=True)
        tag = f"{unit_of(ex)} · {topic_of(ex)}" if ex.get("topic") else UNCATEGORIZED
        header.caption(f"🏷 {tag} · {ex.get('exercise_class') or class_of(ex, section['title'])}")
        if corner is not None:
            corner.button("✔ All OK", key=f"all_ok|{key}", on_click=_on_all_ok,
                          args=(json_path, sections, ex, section["title"]),
                          help="Everything is right: unit, topic and class as shown, statement and answer OK")
        if course is not None:
            show_check_menus(ex, key, course, json_path, sections, section["title"])
            if ex.get("statement_check") in ERRORS:
                show_statement_editor(ex, key, json_path, sections)
        else:
            checked = [f"Unit: {ex['unit_checked']}" if ex.get("unit_checked") else "",
                       f"Topic: {ex['topic_checked']}" if ex.get("topic_checked") else "",
                       f"Class: {ex['exercise_class_checked']}" if ex.get("exercise_class_checked") else "",
                       f"Statement: {ex['statement_check']}" if ex.get("statement_check") else "",
                       f"Answer: {ex['answer_check']}" if ex.get("answer_check") else ""]
            if any(checked):
                st.caption("✔ Checked — " + " · ".join(c for c in checked if c))

        # The corrected version (if any) is shown instead of the extracted one.
        statement = {"context": ex.get("context", ""), "text": ex["text"], "choices": ex.get("choices", {}),
                     **(ex.get("statement_fixed") or {})}
        answer = {"answer": ex.get("answer", ""), "explanation": ex.get("explanation", ""),
                  **(ex.get("answer_fixed") or {})}
        if statement["context"]:
            st.info(as_markdown(statement["context"]))
        if statement["text"].strip() or ex.get("images"):
            show_with_images(statement["text"], ex.get("images", []), json_path.parent,
                             elsewhere=" ".join(statement["choices"].values()))
        else:
            st.markdown("_(no text — probably an image in the PDF)_")
        for letter, choice in statement["choices"].items():
            if IMAGE_MARKER.search(choice):
                marked_images = [i for i in ex.get("images", []) if f"[[IMG:{Path(i).stem}]]" in choice]
                show_with_images(f"**({letter})** {choice}", marked_images, json_path.parent)
            else:
                st.markdown(f"**({letter})** {as_markdown(choice) or '_(image)_'}")
        if course is not None:
            show_check(st.columns([3, 7.4])[0], ex, key, "answer", "Answer", json_path, sections)
            if ex.get("answer_check") in ERRORS:
                show_answer_editor(ex, key, json_path, sections)
                answer = {**answer, **(ex.get("answer_fixed") or {})}
        if answer["answer"] or answer["explanation"]:
            with st.expander("Show answer"):
                if answer["answer"]:
                    st.success(f"Answer: ({answer['answer']})")
                show_with_images(answer["explanation"], ex.get("explanation_images", []), json_path.parent,
                                 steps=True)

# --- Raw JSON (useful for debugging the extractor) -----------------------------
with st.expander("Show raw JSON for this section"):
    st.json(section, expanded=False)
