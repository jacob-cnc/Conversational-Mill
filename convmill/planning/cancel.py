"""Cooperative cancel for background planning.

The GUI plans on a worker thread and drops results that a newer edit made
stale. Without a way to stop, a slow plan (a large adaptive pocket, or a
mistyped size) kept the single worker busy and every later edit queued
behind it, so the program looked hung. The worker now runs each plan
inside ``watching(event)``; long loops call ``check()``, which raises
``PlanCancelled`` once a newer request has set the event. Outside a
watched plan (CLI, tests) ``check()`` does nothing.
"""

from __future__ import annotations

import threading
from contextlib import contextmanager

_local = threading.local()


class PlanCancelled(Exception):
    pass


@contextmanager
def watching(event: threading.Event):
    prev = getattr(_local, "event", None)
    _local.event = event
    try:
        yield
    finally:
        _local.event = prev


def check() -> None:
    ev = getattr(_local, "event", None)
    if ev is not None and ev.is_set():
        raise PlanCancelled()
