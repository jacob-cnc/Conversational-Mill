"""Canonical JSON and content digests (revision identity, A2/A3)."""

from __future__ import annotations

import hashlib
import json

DERIVED_KEYS = ("generated", "ui", "app_version")


def canonical(data) -> bytes:
    return json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                      allow_nan=False).encode("utf-8")


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def of(data) -> str:
    return sha256(canonical(data))[:16]


def job_identity(job) -> str:
    """Identity of the job's inputs, excluding derived metadata."""
    d = job.to_dict()
    for k in DERIVED_KEYS:
        d.pop(k, None)
    d.pop("approvals", None)
    return sha256(canonical(d))
