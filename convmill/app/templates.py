"""Named operation templates (architecture "reusable JSON templates"; P3/P4).

A template keeps an operation's kind, tool number, feeds and speed, feed
start and retract references and its kind's settings, by name, as one JSON
file in the app data folder. Applying one makes a new operation on the
selected geometry. Dimensions never come from a template (A4 defaults rule:
"never silently inherit dimensions, geometry, XY start or bottom Z"):
surface and bottom Z stay blank, and thread/chamfer sizes are left out.
"""

from __future__ import annotations

import json
import os
import re

from convmill.app import storage
from convmill.app.edits import NOT_INHERITED, add_operation
from convmill.core import registry
from convmill.core.model import Cutting, Heights, Job, Operation, ZRef
from convmill.core.persistence import atomic_write

SCHEMA = "conversational-mill/op-template"
VERSION = 1


class TemplateError(ValueError):
    pass


def templates_dir() -> str:
    return os.path.join(storage.data_dir(), "templates")


def from_operation(op: Operation, name: str) -> dict:
    if op.is_event:
        raise TemplateError("manual events have no settings to keep")
    params = op.params.to_dict()
    for key in NOT_INHERITED.get(op.kind, ()):
        params.pop(key, None)
    return {"schema": SCHEMA, "version": VERSION, "name": name, "kind": op.kind,
            "tool": op.tool, "cutting": op.cutting.to_dict(),
            "feed_start": op.heights.feed_start.to_dict(),
            "retract": op.heights.retract.to_dict(), "params": params}


def check(t: dict) -> dict:
    if not isinstance(t, dict) or t.get("schema") != SCHEMA:
        raise TemplateError("not an operation template")
    if t.get("version") != VERSION:
        raise TemplateError(f"template version {t.get('version')!r} is not supported")
    if registry.operation_kind(t.get("kind", "")) is None:
        raise TemplateError(f"unknown operation kind {t.get('kind')!r}")
    return t


def apply(job: Job, t: dict, feature_ids=(), after=None) -> Operation:
    """A new operation from a template; one call per undo step (checkpoint first)."""
    check(t)
    op = add_operation(job, t["kind"], feature_ids, after=after)
    op.name = _unique(job, t["name"], op)
    op.tool = t.get("tool")
    op.tool_seen = None
    op.cutting = Cutting.from_dict(t.get("cutting") or {})
    op.heights = Heights(feed_start=ZRef.from_dict(t.get("feed_start") or {}),
                         retract=ZRef.from_dict(t.get("retract") or {}))
    fresh = op.params.to_dict()
    data = {**fresh, **(t.get("params") or {})}
    for key in NOT_INHERITED.get(t["kind"], ()):
        data[key] = fresh.get(key)
    op.params = type(op.params).from_dict(data)
    return op


def _unique(job, base, op) -> str:
    names = {o.name for o in job.operations if o is not op}
    name, n = base, 2
    while name in names:
        name, n = f"{base} {n}", n + 1
    return name


class TemplateStore:
    def __init__(self, folder: str = ""):
        self.folder = folder or templates_dir()

    def _path(self, name: str) -> str:
        slug = re.sub(r"[^A-Za-z0-9._-]+", "_", name.strip()).strip("._") or "template"
        return os.path.join(self.folder, slug + ".json")

    def names(self) -> list:
        return [t["name"] for t in self.all()]

    def all(self) -> list:
        out = []
        try:
            files = sorted(os.listdir(self.folder))
        except FileNotFoundError:
            return out
        for fn in files:
            if not fn.endswith(".json"):
                continue
            try:
                with open(os.path.join(self.folder, fn), encoding="utf-8") as fh:
                    out.append(check(json.load(fh)))
            except (OSError, ValueError):
                continue                          # unreadable templates are skipped
        return sorted(out, key=lambda t: t["name"].lower())

    def get(self, name: str):
        return next((t for t in self.all() if t["name"] == name), None)

    def exists(self, name: str) -> bool:
        return os.path.exists(self._path(name))

    def save(self, t: dict) -> str:
        check(t)
        os.makedirs(self.folder, exist_ok=True)
        path = self._path(t["name"])
        atomic_write(path, json.dumps(t, indent=2))
        return path

    def delete(self, name: str) -> bool:
        try:
            os.unlink(self._path(name))
            return True
        except FileNotFoundError:
            return False
