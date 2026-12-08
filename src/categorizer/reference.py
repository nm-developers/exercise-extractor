"""Read the AP reference database (Excel): courses, their units and their topics."""

import re
from dataclasses import dataclass, field
from pathlib import Path

DEFAULT_REFERENCE = Path("raw_data") / "AP_Reference_Database.xlsx"


@dataclass
class Topic:
    number: str          # "1.2" (also "1.10": taken from the topic id, never from a float)
    name: str            # "Defining Limits and Using Limit Notation"
    unit: str            # "Unit 1: Limits and Continuity"

    @property
    def label(self) -> str:
        return f"{self.number} {self.name}"


@dataclass
class Course:
    course_id: str       # "CALC_AB"
    name: str            # "AP Calculus AB"
    topics: dict[str, Topic] = field(default_factory=dict)   # by number


def load_courses(path: Path = DEFAULT_REFERENCE) -> dict[str, Course]:
    """All courses of the database, by course id, with their units and topics."""
    from openpyxl import load_workbook
    if not path.is_file():
        raise FileNotFoundError(f"Reference database not found: {path}")
    workbook = load_workbook(path, read_only=True, data_only=True)
    courses = {row["course_id"]: Course(row["course_id"], row["course_name"])
               for row in _rows(workbook["courses"])}
    units = {}
    for row in _rows(workbook["units"]):
        units[row["unit_id"]] = f"Unit {_integer(row['unit_number'])}: {row['unit_name']}"
    for row in _rows(workbook["topics"]):
        course = courses.get(row["course_id"])
        if course is None:
            continue
        number = str(row["topic_id"]).split("-", 1)[-1]          # "CALC_AB-1.10" -> "1.10"
        course.topics[number] = Topic(number, str(row["topic_name"]).strip(), units.get(row["unit_id"], ""))
    workbook.close()
    return courses


def find_course(courses: dict[str, Course], *names: str) -> Course | None:
    """The course a folder or book name refers to: "AP Calculus AB" -> CALC_AB.
    "AP Physics 1" also matches "AP Physics 1: Algebra-Based". Ambiguous or unknown -> None."""
    for name in names:
        text = _normalize(name)
        full = [c for c in courses.values() if _contains(text, _normalize(c.name))]
        short = [c for c in courses.values() if _contains(text, _normalize(c.name.split(":")[0]))]
        for candidates in (full, short):
            if len(candidates) == 1:
                return candidates[0]
    return None


def _rows(sheet):
    rows = sheet.iter_rows(values_only=True)
    header = [str(h).strip() if h is not None else "" for h in next(rows)]
    for values in rows:
        if values and values[0] not in (None, ""):
            yield dict(zip(header, values))


def _integer(value) -> str:
    try:
        return str(int(float(value)))
    except (TypeError, ValueError):
        return str(value)


def _normalize(text: str) -> str:
    return " ".join(re.sub(r"[^a-z0-9]+", " ", text.lower()).split())


def _contains(text: str, phrase: str) -> bool:
    return bool(phrase) and f" {phrase} " in f" {text} "
