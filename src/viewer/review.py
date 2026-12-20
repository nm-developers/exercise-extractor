"""Review table (viewer edit mode, "📋 Review table" tab): one row per exercise of the book, with the
columns of the "exercise_review" sheet of AP_Exercise_Validation_Populated.xlsx (without Exercise ID,
Book ID and JSON page) plus Unit status and Topic status. Ticking "Go" (first column) opens the exercise
in the 📖 Exercises view, in the same browser tab. "🔎 Filters" above the table works like Excel's filters:
choose columns, then the values to show.

Soft teal columns are information about the exercise (read-only); Unit status and Topic status come from
the unit/topic checks in the exercise view (read-only); "Items checked" (free response, read-only): how
many items (a), (b)... have a checked topic, e.g. "3 of 5"; the others are edited here or in the exercise view
and saved at once into the book's .json:
    Statement status -> statement_check      Answer status -> answer_check   (also in the exercise view)
    Explanation status -> explanation_check  Figures / tables status -> figures_check
    Primary defect -> defect   Severity -> severity   Notes / source page -> review_notes
    Category exception -> category_exception
"Extraction review status" is computed.
"""

import pandas as pd
import streamlit as st

EXERCISES_VIEW, REVIEW_VIEW = "📖 Exercises", "📋 Review table"
CHECKS = ["Not checked", "OK", "Error (extraction)", "Error (source)"]
ERRORS = CHECKS[2:]
FIGURE_CHECKS = ["Not checked", "OK", "Error"]
DEFECTS = ["", "OK", "Figure / table", "Formatting", "Math notation"]
SEVERITIES = ["", "OK", "Minor", "Major", "Critical"]
EXCEPTIONS = ["", "OK", "Ambiguous", "Out of scope", "Blocked", "Curriculum mismatch"]

# Editable column -> JSON field.
EDITABLE = {
    "Statement status": "statement_check",
    "Answer status": "answer_check",
    "Explanation status": "explanation_check",
    "Figures / tables status": "figures_check",
    "Primary defect": "defect",
    "Severity": "severity",
    "Notes / source page": "review_notes",
    "Category exception": "category_exception",
}
STATUS_FIELDS = ("statement_check", "answer_check", "explanation_check", "figures_check")

# Soft teal: information about the exercise (read-only).
INFO_COLUMNS = ["Section title", "Part (as extracted)", "Question #", "Record type", "Answer present?",
                "Explanation present?", "Question image refs", "Answer image refs"]
TEAL = "background-color: #DDF2EF; color: #262730"


def review_status(ex: dict) -> str:
    """As the Excel's "Extraction review status": Not started / In progress (not all four statuses) /
    Needs detail (an error without primary defect, severity and notes, or a category exception without
    notes) / Reviewed."""
    statuses = [ex.get(f, "") for f in STATUS_FIELDS]
    if not any(statuses):
        return "Not started"
    if not all(statuses):
        return "In progress"
    if any(s in ERRORS or s == "Error" for s in statuses) and not (ex.get("defect") and ex.get("severity") and ex.get("review_notes")):
        return "Needs detail"
    if ex.get("category_exception") not in ("", "OK", None) and not ex.get("review_notes"):
        return "Needs detail"
    return "Reviewed"


def category_status(ex: dict, kind: str) -> str:
    """Unit/topic status from the checks in the exercise view: OK (checked value = the LLM's),
    Error (a different one, or Undefined) or Not checked."""
    checked = ex.get(f"{kind}_checked", "")
    if not checked:
        return CHECKS[0]
    return "OK" if checked == ex.get(kind, "") else "Error"


def _items_checked(ex: dict) -> str:
    """Free-response questions: how many items (a), (b)... have a checked topic (the topic decides the unit), e.g. "3 of 5"."""
    from viewer.loader import frq_items
    items = frq_items(ex)
    if not items:
        return ""
    checked = ex.get("items_checked") or {}
    return f"{sum(1 for i in items if (checked.get(i) or {}).get('topic_checked'))} of {len(items)}"


def _rows(sections: list[dict]) -> tuple[pd.DataFrame, list[tuple[int, int]]]:
    """One row per exercise, and where each row comes from (section index, exercise index)."""
    records, where = [], []
    for s_index, section in enumerate(sections):
        for e_index, ex in enumerate(section["exercises"]):
            records.append({
                "Go": False,
                "Section title": section["title"],
                "Part (as extracted)": ex.get("part", ""),
                "Question #": ex.get("number"),
                "Record type": "MCQ" if ex.get("choices") else "FRQ",
                "Answer present?": "Yes" if ex.get("answer") else "No",
                "Explanation present?": "Yes" if ex.get("explanation") else "No",
                "Question image refs": len(ex.get("images", [])),
                "Answer image refs": len(ex.get("explanation_images", [])),
                "Unit status": category_status(ex, "unit"),
                "Topic status": category_status(ex, "topic"),
                "Items checked": _items_checked(ex),
                "Statement status": ex.get("statement_check") or CHECKS[0],
                "Answer status": ex.get("answer_check") or CHECKS[0],
                "Explanation status": ex.get("explanation_check") or CHECKS[0],
                "Figures / tables status": ex.get("figures_check") or CHECKS[0],
                "Primary defect": ex.get("defect", ""),
                "Severity": ex.get("severity", ""),
                "Notes / source page": ex.get("review_notes", ""),
                "Category exception": ex.get("category_exception", ""),
                "Extraction review status": review_status(ex),
            })
            where.append((s_index, e_index))
    return pd.DataFrame(records), where


def set_check(ex: dict, kind: str, value: str) -> None:
    """Statement / answer / explanation check, here and in the exercise view. An error starts the corrected
    version from the extracted text (which is never changed); OK / Not checked removes it."""
    ex[f"{kind}_check"] = "" if value == CHECKS[0] else value
    if value in ERRORS:
        if not ex.get(f"{kind}_fixed"):
            ex[f"{kind}_fixed"] = {
                "statement": lambda: {"context": ex.get("context", ""), "text": ex.get("text", ""),
                                      "choices": dict(ex.get("choices", {}))},
                "answer": lambda: {"answer": ex.get("answer", "")},
                "explanation": lambda: {"explanation": ex.get("explanation", "")},
            }[kind]()
    else:
        ex[f"{kind}_fixed"] = {}


def _on_edit(key: str, sections: list[dict], where: list[tuple[int, int]], save, book_link: str) -> None:
    """Copy the cells changed in the table into the exercises, and save the .json. A ticked "Go" opens
    that exercise in the exercise view (same browser tab)."""
    changes = st.session_state[key].get("edited_rows", {})
    edited = False
    for row, columns in changes.items():
        s_index, e_index = where[int(row)]
        ex = sections[s_index]["exercises"][e_index]
        if columns.get("Go"):
            st.query_params["book"] = book_link
            st.query_params["ex"] = ex.get("exercise_id", "")
            if "section" in st.query_params:
                del st.query_params["section"]
            st.session_state["view"] = EXERCISES_VIEW
            st.session_state.pop("target_filters", None)      # a new jump: the filters start from here
        for column, value in columns.items():
            if column != "Go":
                edited = True
            field = EDITABLE.get(column)
            if field in ("statement_check", "answer_check", "explanation_check"):
                set_check(ex, field.split("_")[0], value or CHECKS[0])
            elif field in STATUS_FIELDS:
                ex[field] = "" if (value or CHECKS[0]) == CHECKS[0] else value
            elif field:
                ex[field] = value or ""
    if edited:
        save()
    if changes:
        # A new table next time (fresh from the .json), so old edits are never applied again.
        st.session_state["review_version"] = st.session_state.get("review_version", 0) + 1


FILTERABLE = ["Section title", "Part (as extracted)", "Record type", "Answer present?", "Explanation present?",
              "Unit status", "Topic status", "Items checked", "Statement status", "Answer status", "Explanation status",
              "Figures / tables status", "Primary defect", "Severity", "Category exception",
              "Extraction review status"]


def _filtered(table: pd.DataFrame, where: list[tuple[int, int]], book: str):
    """Filters like Excel's: pick columns, then the values to show in each one. Returns the rows left,
    where each one comes from, and a signature of the filters (part of the table's key)."""
    with st.expander("🔎 Filters", expanded=bool(st.session_state.get(f"filter_columns|{book}"))):
        columns = st.multiselect("Filter by column", FILTERABLE, key=f"filter_columns|{book}")
        mask = pd.Series(True, index=table.index)
        signature = []
        for column, box in zip(columns, st.columns(min(len(columns), 4) or 1) * len(columns)):
            values = [v for v in dict.fromkeys(table[column].astype(str))]
            chosen = box.multiselect(column, values, key=f"filter|{book}|{column}",
                                     placeholder="All")
            if chosen:
                mask &= table[column].astype(str).isin(chosen)
                signature.append(f"{column}={'+'.join(chosen)}")
        if columns:
            st.caption(f"{int(mask.sum())} of {len(table)} exercises")
    kept = [i for i, keep in enumerate(mask) if keep]
    return table[mask].reset_index(drop=True), [where[i] for i in kept], abs(hash("|".join(signature)))


def show(json_path, sections: list[dict], save, book_link: str) -> None:
    """The review tab. `save()` writes `sections` back to the book's .json; `book_link`: the .json path
    inside the output folder (the "Go" links open the exercise view on each exercise, in a new tab)."""
    table, where = _rows(sections)
    if table.empty:
        st.info("This book has no exercises.")
        return
    table, where, signature = _filtered(table, where, json_path.stem)
    if table.empty:
        st.info("No exercise matches these filters.")
        return
    key = f"review|{json_path.stem}|{st.session_state.get('review_version', 0)}|{signature}"
    style = table.style
    styled = (getattr(style, "map", None) or style.applymap)(lambda _: TEAL, subset=INFO_COLUMNS)  # pandas 2.1+ / older
    st.data_editor(
        styled, key=key, hide_index=True, height=650, num_rows="fixed",
        disabled=[c for c in table.columns if c not in EDITABLE and c != "Go"],
        column_config={
            **{c: st.column_config.SelectboxColumn(options=CHECKS, required=True)
               for c in ("Statement status", "Answer status", "Explanation status")},
            "Figures / tables status": st.column_config.SelectboxColumn(options=FIGURE_CHECKS, required=True),
            "Primary defect": st.column_config.SelectboxColumn(options=DEFECTS),
            "Severity": st.column_config.SelectboxColumn(options=SEVERITIES),
            "Category exception": st.column_config.SelectboxColumn(options=EXCEPTIONS),
            "Notes / source page": st.column_config.TextColumn(width="large"),
            "Go": st.column_config.CheckboxColumn("Go", width="small",
                                                  help="Tick to open this exercise in the 📖 Exercises view"),
            "Question #": st.column_config.NumberColumn(format="%d"),
        },
        on_change=_on_edit, args=(key, sections, where, save, book_link),
    )
