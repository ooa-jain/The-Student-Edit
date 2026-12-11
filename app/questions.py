"""Question codes: "B1.1 I attend classes…" -> code "B1.1", Mongo key "B1_1"."""
from __future__ import annotations

import re

_CODE = re.compile(r"^\s*([A-Z]\d+(?:\.\d+)?[a-z]?)\b")

# The ten sections of the survey, in order (as on the survey page).
SECTIONS = [
    "Before we start", "About you", "Learning & why you're here", "Your inner weather",
    "Habits, belonging & teaching", "School → college", "Real talk: class chaos",
    "Feelings & future", "Build a better first year", "In your own words",
]

NAME_CODE, PROGRAMME_CODE, CONTACT_CODE = "A1", "A2", "C10"


def code_of(title: str, fallback_index: int) -> str:
    m = _CODE.match(title or "")
    return m.group(1) if m else f"Q{fallback_index + 1}"


def key_of(code: str) -> str:
    """Mongo field names cannot contain dots."""
    return code.replace(".", "_")


def block_of(code: str) -> str:
    return code.split(".")[0]


def number(value: str):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def sort_values(values):
    """Numbers in numeric order, everything else after, alphabetically."""
    return sorted(values, key=lambda v: (number(v) is None, number(v) or 0, str(v).lower()))
