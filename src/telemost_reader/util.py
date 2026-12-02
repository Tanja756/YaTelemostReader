"""Small helpers shared by the package."""

from __future__ import annotations


def compact(data: dict) -> dict:
    """Drop empty values so JSON payloads stay small and readable."""
    return {key: value for key, value in data.items() if value not in (None, "", [], False, 0)}
