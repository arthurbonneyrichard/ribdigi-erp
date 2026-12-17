"""Keep a spreadsheet from running text that a person typed as a formula."""

from __future__ import annotations

_STARTS = ("=", "+", "-", "@", "\t", "\r")


def is_formula_like(value) -> bool:
    if not isinstance(value, str) or not value.startswith(_STARTS):
        return False
    try:
        float(value.replace(",", ""))
    except ValueError:
        return True
    return False  # a signed number such as -12.50 stays a number


def safe_text(value):
    """For CSV: a leading apostrophe makes the cell plain text. Anything else is unchanged."""
    return "'" + value if is_formula_like(value) else value


def restore_text(value: str) -> str:
    """Undo ``safe_text`` when an exported file is imported again."""
    if value.startswith("'") and is_formula_like(value[1:]):
        return value[1:]
    return value
