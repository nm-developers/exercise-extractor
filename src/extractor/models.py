"""Data structures shared by the whole package."""

from dataclasses import dataclass, field


@dataclass
class Exercise:
    number: int
    text: str                                          # the question itself
    choices: dict[str, str] = field(default_factory=dict)  # {"A": "...", "B": "..."} for multiple choice
    context: str = ""                                  # shared text, e.g. "Questions 5 and 6 refer to..."
    part: str = ""                                     # e.g. "Section I: Multiple Choice"
    page: int = 0                                      # page where the exercise starts
    answer: str = ""                                   # correct option ("B") for multiple choice
    explanation: str = ""                              # solution / explanation text
    images: list[str] = field(default_factory=list)    # figure files, relative to the .json (e.g. "Book_images/p27_1.png")
    explanation_images: list[str] = field(default_factory=list)  # images inside the explanation (same format)
    unit: str = ""                                     # AP course unit, e.g. "Unit 1: Limits and Continuity" (categorizer)
    topic: str = ""                                    # AP course topic, e.g. "1.2 Defining Limits and Using Limit Notation"
    unit_checked: str = ""                             # unit chosen by hand in the viewer (--edit); never set by the code
    topic_checked: str = ""                            # topic chosen by hand in the viewer (--edit); never set by the code


@dataclass
class Section:
    title: str                                         # e.g. "Chapter 3 Review Questions"
    start_page: int                                    # 1-based, inclusive
    end_page: int                                      # 1-based, inclusive
    exercises: list[Exercise] = field(default_factory=list)
