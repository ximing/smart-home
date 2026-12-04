"""Name and room matching. No network and no device secrets."""

from __future__ import annotations


def _fold(value: str) -> str:
    return value.strip().casefold()


def text_contains(query: str, text: str | None) -> bool:
    """True when the stripped, casefolded query is a substring of text.

    An empty or whitespace-only query never matches.
    """
    if text is None:
        return False
    needle = _fold(query)
    if needle == "":
        return False
    return needle in _fold(text)


def matches_name_or_room(query: str, name: str | None, room: str | None) -> bool:
    """Hit when the query is a substring of the name or of the room."""
    return text_contains(query, name) or text_contains(query, room)


def match_candidates(query: str, rows: list[dict]) -> list[dict]:
    """Return zero, one, or many rows whose name or room contains query.

    Rows are returned as given. Callers must already have dropped secrets.
    """
    return [
        row
        for row in rows
        if matches_name_or_room(query, row.get("name"), row.get("room"))
    ]
