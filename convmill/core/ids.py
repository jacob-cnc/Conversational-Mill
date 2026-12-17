"""Stable identifiers. Short, readable, unique within a job."""

from __future__ import annotations

import uuid


def new_id(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:8]}"


def next_label(existing: set, prefix: str) -> str:
    """Operator-facing short label such as F3 or OP4, unique in ``existing``."""
    n = 1
    while f"{prefix}{n}" in existing:
        n += 1
    return f"{prefix}{n}"
