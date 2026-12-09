"""Small text utilities with deliberate bugs for Patchwright E2E evaluation."""
from __future__ import annotations


def slugify(text: str) -> str:
    return text.strip().lower().replace(" ", "-")


def truncate(text: str, max_len: int) -> str:
    if len(text) <= max_len:
        return text
    return text[:max_len] + "..."
