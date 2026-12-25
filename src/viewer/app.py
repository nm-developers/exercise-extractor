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

from extractor.ids import exercise_ids
from extractor.items import item_label, split_explanation, split_question, with_item_breaks
from extractor.models import PRACTICE_TEST_CLASS, TOPIC_CLASS
from viewer.loader import UNCATEGORIZED, class_of, filter_exercises, find_books, frq_items, load_sections, topic_of, unit_of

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


IMAGE_ANALYSIS = re.compile(r"<details>.*?</details>", re.DOTALL | re.IGNORECASE)


CONTROL_CHARACTERS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


def as_markdown(text: str) -> str:
    """Make extracted text safe for Markdown, keeping line breaks.

    LaTeX formulas between $...$ are kept so Streamlit renders them as real formulas;
    any other "$" (e.g. "$5") is escaped so it is shown as a plain dollar sign.
    """
    text = IMAGE_ANALYSIS.sub("", text)      # MinerU's own descriptions of figures (not in the book)
    text = CONTROL_CHARACTERS.sub("", text)  # e.g. "\x07" left by some PDFs (shown as a strange symbol)
    text = TEXT_AFTER_TABLE.sub("\\1\n\\2", text)   # "| 8 | 9/2 | Therefore, ..." -> the row, then the text
    parts, last = [], 0
    for m in LATEX_SPAN.finditer(text):
        if not (LATEX_HINT.search(m.group(1)) or _looks_like_math(m, text)):
            continue
        parts.append(text[last:m.start()].replace("$", r"\$"))
        parts.append(f"${m.group(1).strip()}$")
        last = m.end()
    parts.append(text[last:].replace("$", r"\$"))
    markdown_text = "".join(parts).replace("\n", "  \n")
    # A table (rows "| a | b |", from MinerU) needs an empty line before it, and one after it: otherwise
    # the next paragraph is shown as one more row of the table.
    markdown_text = TABLE_END.sub(r"\1\n\n", markdown_text)
    return TABLE_START.sub("\n\n", markdown_text)


# A table row with text after its last "|": the next paragraph (often from the next page) joined to it.
TEXT_AFTER_TABLE = re.compile(r"(?m)^(\|.*\|)[ \t]+([^|\s][^|\n]*)$")
TABLE_START = re.compile(r"  \n(?=\|.*\|\s*\n\|\s*-{3})")
TABLE_END = re.compile(r"(?m)^(\|.*\|)[ \t]*  \n(?!\|)")


def _looks_like_math(m: re.Match, text: str) -> bool:
    """"$x$", "$f(c) = 0$" (MinerU) are formulas too, but "$5 and $10" is money: like Pandoc, the
    content must not start or end with a space, and no digit may follow the closing "$"."""
    content, after = m.group(1), text[m.end():m.end() + 1]
    return content[0] != " " and content[-1] != " " and not after.isdigit() and not re.fullmatch(r"[\d.,]+", content)


STEP = re.compile(r"\s*\b(Step\s+\d+\s*:)")


PART_LABEL = re.compile(r"(?m)^\(([a-z]|ii|iii|iv|vi|vii|viii)\)")     # parts (a)... and sub-items (ii)...


def with_part_labels(markdown_text: str, separated: bool = False, first: bool = True, before: str = "") -> str:
    """Parts of a question, "(a)", "(b)"... at the start of a line, in bold. `separated` (answers): a thin
    grey line before each part (except at the very start of the text, `first`). Only a real part gets the
    line: "(a)", or a letter whose previous letter is a part earlier in the text (`before`: the text of the
    earlier chunks). So "(i)" after "(b)" is a sub-item (roman numeral, like "(ii)"), not part (i)."""
    def label(m: re.Match) -> str:
        letter = m.group(1)
        earlier = before + "\n" + markdown_text[:m.start()]
        is_part = letter == "a" or len(letter) == 1 and re.search(rf"(?m)^(\*\*)?\({chr(ord(letter) - 1)}\)", earlier)
        if separated and is_part and not (first and m.start() == 0):
            return f"\n\n{PART_SEPARATOR}\n\n**({letter})**"
        return f"**({letter})**"
    return PART_LABEL.sub(label, markdown_text)


PART_SEPARATOR = "---"      # Markdown: a thin grey line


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


PAGE_SIZE = 10            # exercises per page

# The exercise number in a yellow disc with a dark brown ring, and a stronger top edge on each exercise's frame,
# so the boundary between two exercises is easy to see (no extra space). Readable in the dark and light themes.
EXERCISE_CSS = """<style>
.exercise-number { display: inline-flex; align-items: center; justify-content: center; min-width: 2.1em;
    height: 2.1em; padding: 0 0.3em; box-sizing: border-box; border-radius: 1.05em;
    background: #ffc800; color: #450d00; border: 2px solid #450d00; box-shadow: 0 0 0 3px #ffc800;
    font-weight: 800; font-size: 1.2em; line-height: 1; vertical-align: middle; margin: 3px; }
div[class*="st-key-exercise_"] { border-top: 3px solid rgba(160, 160, 160, 0.9) !important; }
</style>"""


QUESTION_TYPES = ["MCQ", "FRQ"]


def auto_type_of(ex: dict) -> str:
    """The automatic question type: the extractor's question_type, or from the options (files extracted
    before the field existed). "MCQ": multiple choice; "FRQ": free response."""
    return ex.get("question_type") or ("MCQ" if ex.get("choices") else "FRQ")


def type_of(ex: dict) -> str:
    """The question type shown and filtered on: the one checked by hand, else the automatic one."""
    return ex.get("question_type_checked") or auto_type_of(ex)


def page_buttons(page_key: str, page: int, page_count: int, where: str) -> None:
    """◀ Previous · page n of m · Next ▶ (above and below the exercises)."""
    def go(to: int) -> None:
        st.session_state[page_key] = to
    back, label, forward = st.columns([1.3, 3, 1.3])
    back.button("◀ Previous", key=f"previous|{where}", disabled=page == 0, on_click=go, args=(page - 1,),
                width="stretch")
    label.markdown(f"<div style='text-align:center;padding-top:0.4rem'>Page {page + 1} of {page_count}</div>",
                   unsafe_allow_html=True)
    forward.button("Next ▶", key=f"next|{where}", disabled=page >= page_count - 1, on_click=go, args=(page + 1,),
                   width="stretch")


def scroll_to_top(nonce: str) -> None:
    """Scroll the page to the top, with a tiny invisible piece of JavaScript. `nonce` makes it run again
    (an identical component would not be redrawn). If Streamlit renames its page container, nothing
    happens (no error)."""
    st.iframe(f"""<script>// {json.dumps(nonce)}
        const toTop = () => {{
            const page = window.parent.document;
            for (const box of page.querySelectorAll('[data-testid="stMain"], [data-testid="stAppViewContainer"], section.main'))
                box.scrollTo(0, 0);
            window.parent.scrollTo(0, 0);
        }};
        toTop(); setTimeout(toTop, 150); setTimeout(toTop, 500);
    </script>""", height=1)


def kept_images(images: list[str], original: str, shown: str) -> list[str]:
    """The images to show with a corrected text: an image whose marker was in the original text but is
    not in the corrected one was replaced by hand (e.g. by LaTeX), so it is left out. Images that never
    had a marker (figures placed before the question) are kept."""
    in_original, in_shown = set(IMAGE_MARKER.findall(original)), set(IMAGE_MARKER.findall(shown))
    return [i for i in images if Path(i).stem in in_shown or Path(i).stem not in in_original]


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
            markdown_text = with_part_labels(as_markdown(chunk.strip()), separated=steps, first=i == 0,
                                             before="\n".join(chunks[:i:2]))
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
SAVED = " · corrected ✓"                       # menu label of an error whose correction is saved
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
    """The topic decides the unit: a checked topic sets the checked unit to the topic's unit."""
    value = st.session_state[widget]
    ex["topic_checked"] = "" if value == NOT_CHECKED else value
    if _real(ex["topic_checked"]):
        ex["unit_checked"] = _unit_of_topic(course, ex["topic_checked"]) or ex.get("unit_checked", "")
    _save(json_path, sections)


def _on_item(json_path, sections, ex, letter, what, widget, course):
    """Unit or topic of one item of a free-response question, saved in
    "items_checked": {"a": {"unit_checked": ..., "topic_checked": ...}, ...}. The topic decides the unit;
    a unit that doesn't match the topic clears the topic."""
    value = st.session_state[widget]
    value = "" if value == NOT_CHECKED else value
    items = dict(ex.get("items_checked") or {})
    item = dict(items.get(letter) or {})
    if what == "topic":
        item["topic_checked"] = value
        if _real(value):
            item["unit_checked"] = _unit_of_topic(course, value) or item.get("unit_checked", "")
    else:
        item["unit_checked"] = value
        topic = item.get("topic_checked", "")
        if _real(topic) and _real(value) and _unit_of_topic(course, topic) != value:
            item["topic_checked"] = ""
    item = {k: v for k, v in item.items() if v}
    if item:
        items[letter] = item
    else:
        items.pop(letter, None)
    ex["items_checked"] = dict(sorted(items.items()))
    _save(json_path, sections)


def _on_item_accept(json_path, sections, ex, letter, course):
    """✔ next to an item: the categorizer's topic for it is right (its unit is set too)."""
    topic = ((ex.get("items") or {}).get(letter) or {}).get("topic", "")
    if topic:
        items = dict(ex.get("items_checked") or {})
        items[letter] = {"unit_checked": _unit_of_topic(course, topic), "topic_checked": topic}
        ex["items_checked"] = dict(sorted(items.items()))
        _save(json_path, sections)


def _on_class(json_path, sections, ex, widget):
    value = st.session_state[widget]
    ex["exercise_class_checked"] = "" if value == NOT_CHECKED else value
    _save(json_path, sections)


def _on_type(json_path, sections, ex, widget):
    value = st.session_state[widget]
    ex["question_type_checked"] = "" if value == NOT_CHECKED else value
    _save(json_path, sections)


def _on_accept(json_path, sections, ex, what, section_title, course=None):
    """✔: the automatic value is right — copy it into the checked field (a topic sets its unit too)."""
    if what == "unit":
        ex["unit_checked"] = ex.get("unit", "")
    elif what == "topic":
        ex["topic_checked"] = ex.get("topic", "")
        unit = _unit_of_topic(course, ex["topic_checked"]) if course is not None else ""
        ex["unit_checked"] = unit or ex.get("unit", "")
    elif what == "question_type":
        ex["question_type_checked"] = auto_type_of(ex)
    else:
        ex["exercise_class_checked"] = class_of({"exercise_class": ex.get("exercise_class")}, section_title)
    _save(json_path, sections)


def _on_check(json_path, sections, ex, kind, widget, key):
    """Statement, answer or explanation check. An error starts the corrected version from the extracted
    text and opens its edit boxes (also when an error is chosen again for an already corrected text);
    OK / Not checked removes it (the corrected field is filled only when there is an error)."""
    from viewer.review import set_check
    value = st.session_state[widget]
    if value.endswith(SAVED):
        return                                     # the current, already corrected, state
    set_check(ex, kind, value)
    st.session_state[f"editing|{kind}|{key}"] = value in ERRORS
    _save(json_path, sections)


def _editing(ex: dict, key: str, kind: str) -> bool:
    """Are the edit boxes of this statement / answer / explanation open? They open when an error is
    chosen and close when the correction is saved. (After a restart: open only if nothing is saved yet.)"""
    return ex.get(f"{kind}_check") in ERRORS and st.session_state.get(f"editing|{kind}|{key}",
                                                                       not ex.get(f"{kind}_fixed"))


def _on_statement_ok(json_path, sections, ex):
    """✔ (end of the statement): the problem statement is right. Unit, topic, class and type are not touched;
    a statement already marked as an error (with its correction) is left as it is."""
    if ex.get("statement_check") not in ERRORS:
        ex["statement_check"], ex["statement_fixed"] = "OK", {}
        _save(json_path, sections)


def _on_answer_ok(json_path, sections, ex):
    """✔ (end of the answer): the answer and the explanation are right. A check already marked as an error
    (with its correction) is left as it is."""
    for kind in ("answer", "explanation"):
        if ex.get(f"{kind}_check") not in ERRORS:
            ex[f"{kind}_check"], ex[f"{kind}_fixed"] = "OK", {}
    _save(json_path, sections)


def _on_all_ok(json_path, sections, ex, section_title):
    """✔ All OK: the automatic unit, topic and class are right, and the statement, answer, explanation and
    figures / tables are correct."""
    if not frq_items(ex):                  # (questions split into items have a unit and topic per item)
        if ex.get("unit"):
            ex["unit_checked"] = ex["unit"]
        if ex.get("topic"):
            ex["topic_checked"] = ex["topic"]
    ex["exercise_class_checked"] = class_of({"exercise_class": ex.get("exercise_class")}, section_title)
    ex["question_type_checked"] = auto_type_of(ex)
    for kind in ("statement", "answer", "explanation"):
        ex[f"{kind}_check"], ex[f"{kind}_fixed"] = "OK", {}
    ex["figures_check"] = "OK"
    _save(json_path, sections)


def _button(column, label_help, key, on_click, args, disabled=False):
    column.markdown("<div style='height:1.75rem'></div>", unsafe_allow_html=True)
    column.button("✔", key=key, help=label_help, disabled=disabled, on_click=on_click, args=args)


def show_check_menus(ex: dict, key: str, course, json_path: Path, sections: list[dict], section_title: str) -> None:
    """Class, question type, unit and topic: the checked menu with its ✔ button, next to (or below) the
    automatic value. Class (left) and question type (right) share one line."""
    column1, column2, column3, column4, _ = st.columns([4, 0.7, 4, 0.7, 2])
    class_now = ex.get("exercise_class_checked", "")
    options = [NOT_CHECKED, PRACTICE_TEST_CLASS, TOPIC_CLASS]
    widget = f"class|{key}|{class_now}"
    column1.selectbox("Exercise class (checked)", options,
                      index=options.index(class_now) if class_now in options else 0,
                      key=widget, on_change=_on_class, args=(json_path, sections, ex, widget))
    _button(column2, "The automatic class is right", f"ok_class|{key}", _on_accept,
            (json_path, sections, ex, "class", section_title))
    type_now = ex.get("question_type_checked", "")
    options = [NOT_CHECKED, *QUESTION_TYPES]
    widget = f"qtype|{key}|{type_now}"
    column3.selectbox("Question type (checked)", options, index=options.index(type_now) if type_now in options else 0,
                      key=widget, on_change=_on_type, args=(json_path, sections, ex, widget),
                      help=f"MCQ: multiple choice · FRQ: free response. Automatic: {auto_type_of(ex)}")
    _button(column4, f"The automatic type ({auto_type_of(ex)}) is right", f"ok_qtype|{key}", _on_accept,
            (json_path, sections, ex, "question_type", section_title))

    if frq_items(ex):
        return                                 # free response with items: unit and topic per item, below the statement
    units = list(dict.fromkeys(t.unit for t in course.topics.values()))
    unit_now = ex.get("unit_checked", "")
    topics = [t.label for t in course.topics.values()]      # all of them: the topic decides the unit

    with st.container(border=True):            # frame: everything about the unit
        column1, column2, column3 = st.columns([5.7, 5, 0.7])
        column1.markdown(f"<div style='height:1.75rem'></div><span style='color:gray'>Unit (LLM):</span> "
                         f"{ex.get('unit') or '—'}", unsafe_allow_html=True)
        options = [NOT_CHECKED, UNDEFINED, *units]
        widget = f"unit|{key}|{unit_now}"
        column2.selectbox("Unit (checked)", options, index=options.index(unit_now) if unit_now in options else 0,
                          key=widget, on_change=_on_unit, args=(json_path, sections, ex, widget, course))
        _button(column3, "The LLM's unit is right", f"ok_unit|{key}", _on_accept,
                (json_path, sections, ex, "unit", section_title), disabled=not ex.get("unit"))

    with st.container(border=True):            # frame: everything about the topic
        st.markdown(f"<span style='color:gray'>Topic (LLM):</span> {ex.get('topic') or '—'}",
                    unsafe_allow_html=True)
        column1, column2, _ = st.columns([10.7, 0.7, 0.01])
        topic_now = ex.get("topic_checked", "")
        options = [NOT_CHECKED, UNDEFINED, *topics]
        widget = f"topic|{key}|{topic_now}"
        column1.selectbox("Topic (checked)", options, index=options.index(topic_now) if topic_now in options else 0,
                          key=widget, on_change=_on_topic, args=(json_path, sections, ex, widget, course))
        _button(column2, "The LLM's topic is right (its unit is set too)", f"ok_topic|{key}", _on_accept,
                (json_path, sections, ex, "topic", section_title, course), disabled=not ex.get("topic"))


ITEM_SEPARATOR = "<hr style='margin:0.2rem 0; border:none; border-top:1px solid rgba(128,128,128,0.45)'>"


def show_explanation(ex: dict, explanation: str, json_path: Path) -> None:
    """The explanation (corrected, if any) with its images; for a free-response question split into items,
    a thin line between the solutions of items A, B, C..."""
    images = kept_images(ex.get("explanation_images", []), ex.get("explanation", ""), explanation)
    letters = frq_items(ex)
    parts = split_explanation({**ex, "explanation_fixed": {}, "explanation": explanation}, letters) if letters else {}
    if len(parts) < 2:
        show_with_images(explanation, images, json_path.parent, steps=True)
        return
    text = CONTROL_CHARACTERS.sub("", explanation)
    first = min(text.find(p) for p in parts.values() if text.find(p) >= 0)
    pieces = [text[:first]] + [parts[letter] for letter in letters if letter in parts]
    for i, piece in enumerate(pieces):
        if i > 1:
            st.markdown(ITEM_SEPARATOR, unsafe_allow_html=True)
        if piece.strip():
            show_with_images(piece, [im for im in images if f"[[IMG:{Path(im).stem}]]" in piece],
                             json_path.parent, steps=True, elsewhere=piece)
    marked = set(IMAGE_MARKER.findall(text))
    for image in images:                     # images with no marker at all: at the end, as before
        if Path(image).stem not in marked:
            show_image(json_path.parent / image)


def show_frq(statement: dict, ex: dict, key: str, course, letters: list[str], json_path: Path,
             sections: list[dict]) -> None:
    """Free-response question split into items (edit mode): the shared introduction (stem), then each item's
    text with its own Unit and Topic menus right below it. Uses the corrected statement if there is one."""
    stem, texts = split_question({**ex, "statement_fixed": {}, "text": statement["text"]})
    whole = lambda s: " ".join([s.get("context", ""), s.get("text", ""), *s.get("choices", {}).values()])
    images = kept_images(ex.get("images", []), whole(ex), whole(statement))
    if statement["context"]:
        st.info(as_markdown(statement["context"]))
    if stem.strip() or images:              # (images without a marker go here, after the introduction)
        show_with_images(stem, images, json_path.parent, elsewhere=" ".join(texts.values()))
    units = list(dict.fromkeys(t.unit for t in course.topics.values()))
    for letter in letters:
        if letter not in texts:
            continue
        item_images = [i for i in images if f"[[IMG:{Path(i).stem}]]" in texts[letter]]
        show_with_images(texts[letter], item_images, json_path.parent, elsewhere=texts[letter])
        show_item_menu(ex, key, course, letter, units, json_path, sections)


def show_item_menu(ex: dict, key: str, course, letter: str, units: list[str], json_path: Path,
                   sections: list[dict]) -> None:
    """One item's Unit and Topic (checked) and the categorizer's answer for it, with a ✔ that accepts
    it. The topic decides the unit; a unit narrows the topic list."""
    checked = ex.get("items_checked") or {}
    predicted = ex.get("items") or {}
    with st.container(border=True):
        unit_now = (checked.get(letter) or {}).get("unit_checked", "")
        topic_now = (checked.get(letter) or {}).get("topic_checked", "")
        column1, column2, column3, column4 = st.columns([0.5, 4.2, 6, 0.7], vertical_alignment="center")
        column1.markdown(f"**{item_label(ex, letter)}**")
        options = [NOT_CHECKED, UNDEFINED, *units]
        widget = f"item_unit|{key}|{letter}|{unit_now}"
        column2.selectbox(f"Unit of item ({letter})", options, label_visibility="collapsed",
                          index=options.index(unit_now) if unit_now in options else 0, key=widget,
                          on_change=_on_item, args=(json_path, sections, ex, letter, "unit", widget, course))
        topics = [t.label for t in course.topics.values() if not _real(unit_now) or t.unit == unit_now]
        options = [NOT_CHECKED, UNDEFINED, *topics]
        widget = f"item_topic|{key}|{letter}|{unit_now}|{topic_now}"
        column3.selectbox(f"Topic of item ({letter})", options, label_visibility="collapsed",
                          index=options.index(topic_now) if topic_now in options else 0, key=widget,
                          on_change=_on_item, args=(json_path, sections, ex, letter, "topic", widget, course))
        llm = (predicted.get(letter) or {}).get("topic", "")
        column4.button("✔", key=f"ok_item|{key}|{letter}", help="The LLM's topic for this item is right",
                       disabled=not llm, on_click=_on_item_accept, args=(json_path, sections, ex, letter, course))
        st.markdown(f"<div style='margin:-0.6rem 0 0 2.2rem; color:gray; font-size:0.85rem'>"
                    f"LLM: {llm or '—'}</div>", unsafe_allow_html=True)


def _on_detail(json_path, sections, ex, field, widget, empty):
    """Review details (figures / tables, primary defect, severity, category exception, notes)."""
    value = st.session_state[widget]
    ex[field] = "" if value == empty else value
    _save(json_path, sections)


def _on_details_ok(json_path, sections, ex):
    """✔ (review details): figures / tables, primary defect, severity and category exception all OK.
    The notes are kept."""
    ex["figures_check"] = ex["defect"] = ex["severity"] = ex["category_exception"] = "OK"
    _save(json_path, sections)


def show_review_details(ex: dict, key: str, json_path: Path, sections: list[dict]) -> None:
    """After the answer box: the review table's other columns, in a frame. Same fields as the table."""
    from viewer.review import DEFECTS, EXCEPTIONS, FIGURE_CHECKS, SEVERITIES
    with st.container(border=True):
        title, corner = st.columns([10, 1.4])
        title.caption("Review details")
        corner.button("✔ All OK", key=f"details_ok|{key}", on_click=_on_details_ok, args=(json_path, sections, ex),
                      help="Figures / tables, primary defect, severity and category exception: OK (notes are kept)")
        menus = [("Figures / tables", "figures_check", FIGURE_CHECKS, FIGURE_CHECKS[0]),
                 ("Primary defect", "defect", DEFECTS, ""),
                 ("Severity", "severity", SEVERITIES, ""),
                 ("Category exception", "category_exception", EXCEPTIONS, "")]
        for column, (label, field, options, empty) in zip(st.columns(4), menus):
            now = ex.get(field, "") or empty
            options = options if now in options else [*options, now]    # keep an older value visible
            widget = f"{field}|{key}|{now}"
            column.selectbox(label, options, index=options.index(now), key=widget,
                             format_func=lambda o: o or "—", on_change=_on_detail,
                             args=(json_path, sections, ex, field, widget, empty))
        widget = f"review_notes|{key}"
        st.text_input("Notes / source page", ex.get("review_notes", ""), key=widget,
                      on_change=_on_detail, args=(json_path, sections, ex, "review_notes", widget, ""))


def show_check(container, ex: dict, key: str, kind: str, label: str, json_path: Path, sections: list[dict]) -> None:
    """The check menu. When a correction is saved, the menu shows "Error (…) · corrected ✓"; choosing an
    error again (even the same one) reopens the edit boxes, with the saved correction in them."""
    now = ex.get(f"{kind}_check", "") or CHECKS[0]
    options = list(CHECKS)
    if now in ERRORS and ex.get(f"{kind}_fixed") and not _editing(ex, key, kind):
        options.append(now + SAVED)
        index = len(options) - 1
    else:
        index = CHECKS.index(now) if now in CHECKS else 0
    widget = f"{kind}|{key}|{options[index]}"
    container.selectbox(label, options, index=index, key=widget, on_change=_on_check,
                        args=(json_path, sections, ex, kind, widget, key))


def show_statement(statement: dict, ex: dict, json_path: Path) -> None:
    """Context, question and choices (the corrected version, or the original one)."""
    whole = lambda s: " ".join([s.get("context", ""), s.get("text", ""), *s.get("choices", {}).values()])
    images = kept_images(ex.get("images", []), whole(ex), whole(statement))
    if statement["context"]:
        st.info(as_markdown(statement["context"]))
    if statement["text"].strip() or images:
        # (items written "A. ... B. ..." inside the text: each on its own line, for display only)
        show_with_images(with_item_breaks({**ex, "statement_fixed": {}, "text": statement["text"]}, statement["text"]),
                         images, json_path.parent, elsewhere=" ".join(statement["choices"].values()))
    else:
        st.markdown("_(no text — probably an image in the PDF)_")
    for letter, choice in sorted(statement["choices"].items()):      # (A), (B), (C), (D) in order
        if IMAGE_MARKER.search(choice):
            marked_images = [i for i in images if f"[[IMG:{Path(i).stem}]]" in choice]
            show_with_images(f"**({letter})** {choice}", marked_images, json_path.parent)
        else:
            st.markdown(f"**({letter})** {as_markdown(choice) or '_(image)_'}")


def show_statement_editor(ex: dict, key: str, json_path: Path, sections: list[dict]) -> None:
    """Edit boxes for the corrected statement (only when its check is an error)."""
    # (checks set before the corrected version existed start from the extracted text too)
    fixed = ex.get("statement_fixed") or {"context": ex.get("context", ""), "text": ex.get("text", ""),
                                          "choices": dict(ex.get("choices", {}))}
    with st.form(f"fix_statement|{key}"):
        st.caption(f"✏️ Corrected statement — {ex['statement_check']}")
        context = st.text_area("Context (shared text; may be empty)", fixed.get("context", ""))
        text = st.text_area("Question", fixed.get("text", ""), height=150)
        choices = st.text_area("Choices — one per line: (A) ...", height=130,
                               value="\n".join(f"({k}) {v}" for k, v in sorted(fixed.get("choices", {}).items())))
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
            st.session_state[f"editing|statement|{key}"] = False       # show the result, not the boxes
            st.rerun()


def show_answer_editor(ex: dict, key: str, json_path: Path, sections: list[dict]) -> None:
    """Edit box for the corrected answer option (only when the answer check is an error)."""
    fixed = ex.get("answer_fixed") or {"answer": ex.get("answer", "")}
    with st.form(f"fix_answer|{key}"):
        st.caption(f"✏️ Corrected answer — {ex['answer_check']} (extracted: {ex.get('answer') or '—'})")
        answer = st.text_input("Correct option (e.g. B; empty for free response)", fixed.get("answer", ""))
        if st.form_submit_button("💾 Save"):
            ex["answer_fixed"] = {**fixed, "answer": answer.strip().upper()}
            _save(json_path, sections)
            st.session_state[f"editing|answer|{key}"] = False
            st.rerun()


def show_explanation_editor(ex: dict, key: str, json_path: Path, sections: list[dict]) -> None:
    """Edit box for the corrected explanation (only when the explanation check is an error). The extracted
    explanation is kept in "explanation"; the corrected one goes to "explanation_fixed"."""
    fixed = ex.get("explanation_fixed") or {"explanation": ex.get("explanation", "")}
    with st.form(f"fix_explanation|{key}"):
        st.caption(f"✏️ Corrected explanation — {ex['explanation_check']}")
        explanation = st.text_area("Explanation", fixed.get("explanation", ""), height=260)
        if st.form_submit_button("💾 Save"):
            ex["explanation_fixed"] = {"explanation": explanation}
            _save(json_path, sections)
            st.session_state[f"editing|explanation|{key}"] = False
            st.rerun()


# --- Sidebar: choose file, section and filters --------------------------------
st.sidebar.title("📘 Exercise Viewer")

folder = OUTPUT_FOLDER
books_by_subject = find_books(folder)
if not books_by_subject:
    st.warning(f"No JSON files found in `{folder}/` or its subfolders. Run the extractor first.")
    st.stop()

# A link from the review table ("?book=<path>&ex=<exercise id>") opens the viewer on that exercise.
target_book = st.query_params.get("book", "")
target_exercise = st.query_params.get("ex", "")
target_subject = next((s for s, paths in books_by_subject.items()
                       if any(p.relative_to(folder).as_posix() == target_book for p in paths)), None)

ALL = "All subjects"
subjects = [ALL, *books_by_subject]
subject = st.sidebar.selectbox("Subject", subjects, index=subjects.index(target_subject) if target_subject else 0)
if subject == ALL:
    choices = [(s, p) for s, paths in books_by_subject.items() for p in paths]
else:
    choices = [(subject, p) for p in books_by_subject[subject]]

book_index = next((i for i, (_, p) in enumerate(choices) if p.relative_to(folder).as_posix() == target_book), 0)
book_subject, json_path = st.sidebar.selectbox("Book", choices, index=book_index, format_func=lambda c: c[1].stem)
st.sidebar.caption(json_path.stem)          # the full name (long names are cut in the box above)
sections = load_sections(json_path)
for _section, _ids in zip(sections, exercise_ids(json_path.stem, sections)):   # older files have no IDs
    for _ex, _id in zip(_section["exercises"], _ids):
        _ex.setdefault("exercise_id", _id)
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
target_section = next((i for i, s in enumerate(sections)
                       if any(e.get("exercise_id") == target_exercise for e in s["exercises"])),
                      int(st.query_params.get("section", 0)) if str(st.query_params.get("section", "0")).isdigit() else 0)
section_index = st.sidebar.selectbox("Section", range(len(sections)), format_func=lambda i: section_titles[i],
                                     index=min(target_section, len(sections) - 1))
section = sections[section_index]

# Another book or section: back to the top of the page (Streamlit keeps the scroll position otherwise).
# Only then — a check or a filter changed while reading does not move the page.
shown = (json_path.as_posix(), section_index)
if st.session_state.get("shown_section", shown) != shown:
    scroll_to_top(f"{shown}")
st.session_state["shown_section"] = shown

column1, column2 = st.sidebar.columns(2)
parts = sorted({ex["part"] for ex in section["exercises"] if ex.get("part")})
part = column1.selectbox("Part", ["All", *parts]) if parts else column1.selectbox("Part", ["All"], disabled=True)
exercise_class = column2.selectbox("Exercise class", ["All", PRACTICE_TEST_CLASS, TOPIC_CLASS])


def _ordered(names: set[str]) -> list[str]:
    """Units/topics in course order ("Unit 2" before "Unit 10", "1.2" before "1.10"); Uncategorized last."""
    numbers = lambda name: [int(n) for n in re.findall(r"\d+", name.split(":")[0])] or [0]
    return sorted(names - {UNCATEGORIZED}, key=numbers) + ([UNCATEGORIZED] if UNCATEGORIZED in names else [])


unit = st.sidebar.selectbox("Unit", ["All", *_ordered({unit_of(ex) for ex in section["exercises"]})])
topics = {topic_of(ex) for ex in section["exercises"] if unit == "All" or unit_of(ex) == unit}
topic = st.sidebar.selectbox("Topic", ["All", *_ordered(topics)])
question_type = st.sidebar.selectbox("Question type", ["All", "MCQ", "FRQ"],
                                     help="MCQ: multiple choice (with options) · FRQ: free response")

# Opened from the review table ("?ex=..."): only that exercise is shown. As soon as a filter on the left is
# changed, go back to normal filtering. (Remembered in the session only: the page address is not changed,
# so the section stays where it is; a new "Go" in the review table starts again.)
if target_exercise:
    filters = (json_path.as_posix(), section_index, part, exercise_class, unit, topic, question_type)
    opened = st.session_state.get("target_filters")
    if not opened or opened[0] != target_exercise:            # just opened from the table
        st.session_state["target_filters"] = opened = (target_exercise, filters, False)
    if opened[2] or opened[1] != filters:                     # a filter was changed: ignore the link
        st.session_state["target_filters"] = (target_exercise, opened[1], True)
        target_exercise = ""

# --- Views (edit mode): exercises, and the review table ----------------------------
# A switch instead of st.tabs, so the review table's "Go" can jump to the exercise view.
if EDIT:
    from viewer.review import EXERCISES_VIEW, REVIEW_VIEW
    from viewer.review import show as show_review
    view = st.radio("View", [EXERCISES_VIEW, REVIEW_VIEW], horizontal=True, key="view",
                    label_visibility="collapsed")
    if view == REVIEW_VIEW:
        show_review(json_path, sections, lambda: _save(json_path, sections),
                    json_path.relative_to(folder).as_posix())
        st.stop()
tab_exercises = st.container()

with tab_exercises:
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
    if question_type != "All":
        exercises = [e for e in exercises if type_of(e) == question_type]
    if target_exercise and any(e.get("exercise_id") == target_exercise for e in section["exercises"]):
        exercises = [e for e in section["exercises"] if e.get("exercise_id") == target_exercise]
        info, button = st.columns([5, 1.4])
        info.info(f"From the review table: exercise **{target_exercise}** only.")
        if button.button("Show the whole section"):
            del st.query_params["ex"]
            st.query_params["section"] = str(section_index)
            st.rerun()
    # Pages of PAGE_SIZE exercises: a whole Practice Test at once (about 50 exercises with their menus and
    # formulas) can block the browser long enough to lose its connection to Python. Another book, section
    # or filter starts again at page 1.
    page_key = f"page|{json_path.as_posix()}|{section_index}|{part}|{exercise_class}|{unit}|{topic}|{question_type}"
    page_count = max(1, -(-len(exercises) // PAGE_SIZE))
    if st.session_state.get("shown_page", (page_key,))[0] != page_key:
        st.session_state[page_key] = 0                     # another book, section or filter: page 1
    page = min(st.session_state.get(page_key, 0), page_count - 1)
    first = page * PAGE_SIZE
    on_page = exercises[first:first + PAGE_SIZE]
    if page_count > 1:
        st.write(f"Showing **{first + 1}–{first + len(on_page)}** of **{len(exercises)}** exercise(s)")
        page_buttons(page_key, page, page_count, "top")
    else:
        st.write(f"Showing **{len(exercises)}** exercise(s)")
    if st.session_state.get("shown_page", (page_key, page))[0] == page_key and \
            st.session_state.get("shown_page", (page_key, page)) != (page_key, page):
        scroll_to_top(f"{page_key}|{page}")             # another page of the same list: back to the top
    st.session_state["shown_page"] = (page_key, page)

    st.html(EXERCISE_CSS)
    current_part = None
    for ex in on_page:
        if ex.get("part") and ex["part"] != current_part:
            current_part = ex["part"]
            st.subheader(current_part)

        index_in_section = next(i for i, e in enumerate(section['exercises']) if e is ex)
        with st.container(border=True, key=f"exercise_{section_index}_{index_in_section}"):   # (see EXERCISE_CSS)
            key = f"{json_path.stem}|{section_index}|{index_in_section}"
            header, corner = st.columns([10, 1.4]) if course is not None else (st.container(), None)
            header.markdown(f"<span class='exercise-number'>{ex['number']}</span> &nbsp; "
                            f"<span style='color:gray'>page {ex['page']}</span> &nbsp; "
                            f"<span style='font-size:0.75em;padding:1px 6px;border-radius:4px;border:1px solid #bbb;"
                            f"color:#666'>{type_of(ex)}</span>",
                            unsafe_allow_html=True)
            if course is None:                  # in edit mode, unit, topic and class are in the menus below
                tag = f"{unit_of(ex)} · {topic_of(ex)}" if ex.get("topic") else UNCATEGORIZED
                header.caption(f"🏷 {tag} · {ex.get('exercise_class') or class_of(ex, section['title'])}")
            if corner is not None:
                corner.button("✔ All OK", key=f"all_ok|{key}", on_click=_on_all_ok,
                              args=(json_path, sections, ex, section["title"]),
                              help="Everything is right: unit, topic and class as shown, statement and answer OK")
            if course is not None:
                show_check_menus(ex, key, course, json_path, sections, section["title"])
                show_check(st.columns([4, 7.4])[0], ex, key, "statement", "Problem statement", json_path, sections)
                if _editing(ex, key, "statement"):
                    show_statement_editor(ex, key, json_path, sections)
            else:
                checked = [f"Unit: {ex['unit_checked']}" if ex.get("unit_checked") else "",
                           f"Topic: {ex['topic_checked']}" if ex.get("topic_checked") else "",
                           f"Class: {ex['exercise_class_checked']}" if ex.get("exercise_class_checked") else "",
                           f"Type: {ex['question_type_checked']}" if ex.get("question_type_checked") else "",
                           f"Statement: {ex['statement_check']}" if ex.get("statement_check") else "",
                           f"Answer: {ex['answer_check']}" if ex.get("answer_check") else ""]
                if any(checked):
                    st.caption("✔ Checked — " + " · ".join(c for c in checked if c))

            # The corrected version (if any) is shown instead of the extracted one.
            statement = {"context": ex.get("context", ""), "text": ex["text"], "choices": ex.get("choices", {}),
                         **(ex.get("statement_fixed") or {})}
            answer = {"answer": ex.get("answer", ""), "explanation": ex.get("explanation", ""),
                      **(ex.get("answer_fixed") or {}), **(ex.get("explanation_fixed") or {})}
            if course is not None and (items := frq_items(ex)):
                show_frq(statement, ex, key, course, items, json_path, sections)    # each item with its menus
            else:
                show_statement(statement, ex, json_path)
            if course is not None and ex.get("statement_fixed") and \
                    st.toggle("📄 Show the original statement (as extracted)", key=f"original|statement|{key}"):
                with st.container(border=True):
                    show_statement({"context": ex.get("context", ""), "text": ex["text"],
                                    "choices": ex.get("choices", {})}, ex, json_path)
            if course is not None:
                # ✔ at the end of the statement: the statement only (not unit, topic, class or type)
                _, corner = st.columns([10, 1.4])
                corner.button("✔", key=f"ok_statement|{key}", help="The problem statement is right",
                              on_click=_on_statement_ok, args=(json_path, sections, ex), width="stretch",
                              disabled=ex.get("statement_check") in ERRORS)
                # Edit mode: the answer box is always there, with each check right above what it checks.
                with st.expander("Show answer"):
                    show_check(st.columns([4, 7.4])[0], ex, key, "answer", "Answer", json_path, sections)
                    if _editing(ex, key, "answer"):
                        show_answer_editor(ex, key, json_path, sections)
                    if answer["answer"]:
                        st.success(f"Answer: ({answer['answer']})")
                    if ex.get("answer_fixed") and st.toggle("📄 Show the original answer",
                                                            key=f"original|answer|{key}"):
                        st.caption(f"Extracted answer: ({ex.get('answer') or '—'})")
                    show_check(st.columns([4, 7.4])[0], ex, key, "explanation", "Explanation", json_path, sections)
                    if _editing(ex, key, "explanation"):
                        show_explanation_editor(ex, key, json_path, sections)
                    if answer["explanation"]:
                        show_explanation(ex, answer["explanation"], json_path)
                    if ex.get("explanation_fixed") and st.toggle("📄 Show the original explanation (as extracted)",
                                                                 key=f"original|explanation|{key}"):
                        with st.container(border=True):
                            show_with_images(ex.get("explanation", ""), ex.get("explanation_images", []),
                                             json_path.parent, steps=True)
                    # ✔ at the end: after reading the answer and explanation, mark them right without scrolling up
                    _, corner = st.columns([10, 1.4])
                    corner.button("✔", key=f"ok_answer|{key}", help="The answer and the explanation are right",
                                  on_click=_on_answer_ok, args=(json_path, sections, ex), width="stretch",
                                  disabled=ex.get("answer_check") in ERRORS and ex.get("explanation_check") in ERRORS)
                show_review_details(ex, key, json_path, sections)
            elif answer["answer"] or answer["explanation"]:
                with st.expander("Show answer"):
                    if answer["answer"]:
                        st.success(f"Answer: ({answer['answer']})")
                    show_explanation(ex, answer["explanation"], json_path)

    if page_count > 1:
        page_buttons(page_key, page, page_count, "bottom")

    # --- Raw JSON (useful for debugging the extractor) -----------------------------
    with st.expander("Show raw JSON for this section"):
        st.json(section, expanded=False)
