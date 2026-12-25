"""Data structures shared by the whole package."""

import re
from dataclasses import dataclass, field


PRACTICE_TEST_CLASS = "Practice Test Exercise"
TOPIC_CLASS = "Topic Exercise"
# Section titles of practice tests: "Practice Test 1", "Practice Exam 2", "Diagnostic Test", "Sample Exam"...
PRACTICE_TEST_TITLE = re.compile(r"practice (test|exam)|diagnostic (test|exam)|sample (test|exam)|"
                                 r"mock (test|exam)|full[- ]length (test|exam)", re.IGNORECASE)


def exercise_class_of(section_title: str) -> str:
    """Practice Test Exercise if the section is a practice test, otherwise Topic Exercise."""
    return PRACTICE_TEST_CLASS if PRACTICE_TEST_TITLE.search(section_title) else TOPIC_CLASS


@dataclass
class Exercise:
    number: int
    text: str                                          # the question itself
    stem: str = ""                                     # free response split into items: the shared introduction
    item_texts: dict = field(default_factory=dict)     # ... and each item's text: {"a": "A. Use a right...", ...}
    choices: dict[str, str] = field(default_factory=dict)  # {"A": "...", "B": "..."} for multiple choice
    context: str = ""                                  # shared text, e.g. "Questions 5 and 6 refer to..."
    part: str = ""                                     # e.g. "Section I: Multiple Choice"
    page: int = 0                                      # page where the exercise starts
    answer: str = ""                                   # correct option ("B") for multiple choice
    explanation: str = ""                              # solution / explanation text
    item_explanations: dict = field(default_factory=dict)  # free response: each item's explanation {"a": ...}
    images: list[str] = field(default_factory=list)    # figure files, relative to the .json (e.g. "Book_images/p27_1.png")
    explanation_images: list[str] = field(default_factory=list)  # images inside the explanation (same format)
    unit: str = ""                                     # AP course unit, e.g. "Unit 1: Limits and Continuity" (categorizer)
    topic: str = ""                                    # AP course topic, e.g. "1.2 Defining Limits and Using Limit Notation"
    items: dict = field(default_factory=dict)          # free response split into items (a), (b)...: the categorizer's
                                                       # {"a": {"unit": ..., "topic": ...}, ...} (see items.py)
    unit_checked: str = ""                             # unit chosen by hand in the viewer (--edit); never set by the code
    topic_checked: str = ""                            # topic chosen by hand in the viewer (--edit); never set by the code
    question_type: str = ""                            # "MCQ" (multiple choice: has options) or "FRQ" (free response)
    question_type_checked: str = ""                    # question type chosen by hand in the viewer (--edit)
    exercise_class: str = ""                           # PRACTICE_TEST_CLASS or TOPIC_CLASS (from the section title)
    exercise_class_checked: str = ""                   # class chosen by hand in the viewer (--edit)
    # Checks made by hand in the viewer (--edit): "", "OK", "Error (extraction)" or "Error (source)".
    # The corrected version is filled ONLY when the check is an error; the extracted text above is never changed.
    statement_check: str = ""
    statement_fixed: dict = field(default_factory=dict)  # {"context": ..., "text": ..., "choices": {...}}
    answer_check: str = ""
    answer_fixed: dict = field(default_factory=dict)     # {"answer": ...}
    explanation_fixed: dict = field(default_factory=dict)  # {"explanation": ...} (when explanation_check is an error)
    # Review table (viewer --edit): more checks ("", "OK", "Error (extraction)", "Error (source)") and details.
    explanation_check: str = ""
    figures_check: str = ""                            # figures / tables
    defect: str = ""                                   # primary defect: "Math notation", "Figure / table"...
    severity: str = ""                                 # "Minor", "Major" or "Critical"
    category_exception: str = ""                       # "Ambiguous", "Out of scope", "Blocked", "Curriculum mismatch"
    review_notes: str = ""                             # free notes (e.g. the source page)
    items_checked: dict = field(default_factory=dict)  # free response: {"a": {"topic_checked": ..., "unit_checked": ...}}
    exercise_id: str = ""                              # "<book>-<section>-<code>", e.g. "TPR22-01-IA05" (see ids.py)


MCQ, FRQ = "MCQ", "FRQ"


def question_type_of(exercise: "Exercise") -> str:
    """"MCQ" for a multiple-choice question (it has options), "FRQ" (free response) otherwise."""
    return MCQ if exercise.choices else FRQ


@dataclass
class Section:
    title: str                                         # e.g. "Chapter 3 Review Questions"
    start_page: int                                    # 1-based, inclusive
    end_page: int                                      # 1-based, inclusive
    exercises: list[Exercise] = field(default_factory=list)
