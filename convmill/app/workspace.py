"""The headless application service. GUI and CLI both drive this class.

It owns the open job, the selected profile, the tool snapshot, undo and the
generation rules (A3): only explicit full generation writes NGC; an existing
file that differs from the last generated digest is never silently replaced.
"""

from __future__ import annotations

import datetime as _dt
import os
from dataclasses import dataclass
from typing import Optional

from convmill import __version__
from convmill.core import digest
from convmill.core.model import Approval, Job
from convmill.core.persistence import (LoadReport, atomic_write, dumps, job_from_data,
                                       load_job, save_job)
from convmill.planning.pipeline import ProgramPlan, plan_job
from convmill.posts import get_post
from convmill.profiles.profile import MachineProfile, ProfileStore
from convmill.tools.table import ToolSnapshot, read_table
from convmill.validation.findings import APPROVAL
from convmill.validation.rules import validate

UNDO_LIMIT = 200


class GenerationBlocked(RuntimeError):
    def __init__(self, findings):
        self.findings = findings
        super().__init__("; ".join(f.message for f in findings))


class OutputConflict(RuntimeError):
    """The target NGC exists and is not the file this job last generated."""


@dataclass
class GenerationResult:
    path: str
    digest: str
    revision: int
    units: str
    plan: ProgramPlan
    text: str


class Workspace:
    def __init__(self, job: Optional[Job] = None, profiles: Optional[ProfileStore] = None):
        self.profiles = profiles or ProfileStore(None)
        self.job = job or Job.new()
        self.path = ""
        self.report = LoadReport()
        self.tools: Optional[ToolSnapshot] = None
        self._undo: list = []
        self._redo: list = []
        self.origin = ""                  # recovered draft: the file it was recovered from
        self._saved = _saved_state(self.job)
        self._ensure_profile()

    # -- documents -------------------------------------------------------
    @classmethod
    def open(cls, path: str, profiles: Optional[ProfileStore] = None) -> "Workspace":
        job, report = load_job(path)
        ws = cls(job, profiles)
        ws.path, ws.report = path, report
        ws._saved = _saved_state(job)
        return ws

    def save(self, path: Optional[str] = None) -> str:
        if self.report.read_only and (path is None or path == self.path):
            raise PermissionError("opened read-only (newer schema); use Save As")
        target = path or self.path
        if not target:
            raise ValueError("no file name")
        self._remember_tool_table()
        if not isinstance(getattr(self.job, "ui", None), dict):
            self.job.ui = {}
        self.job.ui["saved_as"] = os.path.abspath(target)   # to notice a copied job
        save_job(self.job, target)
        from convmill.app import storage
        try:
            storage.record_history(self.job.id, target)
            storage.clear_recovery(self.job.id, self.path or "")
        except OSError:
            pass
        if self.origin:                 # a recovered draft is now a saved job
            try:
                storage.clear_recovery(self.job.id, self.origin)
            except OSError:
                pass
            self.origin = ""
        self.path = target
        self.report.read_only = False
        self._saved = _saved_state(self.job)
        return target

    def save_as_copy(self, path: str) -> str:
        """Save As for Op 2: an independent job identity, no approvals or output."""
        from convmill.core.ids import new_id
        copy = Job.from_dict(self.job.to_dict())
        copy.id = new_id("job")
        copy.approvals, copy.generated = [], None
        save_job(copy, path)
        return path

    def recover_text(self) -> str:
        """The job as a recovery draft. It remembers which file it belongs
        to (``ui`` is not part of the job's identity), so a recovered draft
        can offer that file again on Save."""
        self._remember_tool_table()
        data = self.job.to_dict()
        ui = dict(data.get("ui") or {})
        ui["recovered_from"] = self.path or self.origin or ""
        data["ui"] = ui
        import json
        return json.dumps(data, indent=2, ensure_ascii=False, allow_nan=False) + "\n"

    @classmethod
    def recovered(cls, text: str, profiles: Optional[ProfileStore] = None) -> "Workspace":
        """Open a recovery draft. It counts as unsaved work, so closing it
        asks first instead of dropping it silently."""
        ws = cls.from_text(text)
        if profiles is not None:
            ws.profiles = profiles
        ui = ws.job.ui if isinstance(getattr(ws.job, "ui", None), dict) else {}
        ws.origin = ui.pop("recovered_from", "") or ""
        ws._saved = None
        return ws

    @property
    def dirty(self) -> bool:
        # Approvals are saved with the job, so accepting one is a change
        # to save (they stay out of the job identity used for output).
        return _saved_state(self.job) != self._saved

    # -- edits and undo --------------------------------------------------
    def checkpoint(self) -> None:
        """Call before an edit. One checkpoint is one undo step."""
        self._undo.append(self.job.to_dict())
        del self._undo[:-UNDO_LIMIT]
        self._redo.clear()

    def discard_checkpoint(self) -> None:
        """Drop the last checkpoint when the edit it guarded was refused."""
        if self._undo:
            self._undo.pop()

    def drop_checkpoint_if_unchanged(self) -> None:
        """After a refused edit: drop its checkpoint only if the job is still
        the same, so Undo never has an empty step (and a partial change
        stays undoable)."""
        if self._undo and self._undo[-1] == self.job.to_dict():
            self._undo.pop()

    def undo(self) -> bool:
        if not self._undo:
            return False
        self._redo.append(self.job.to_dict())
        self.job = Job.from_dict(self._undo.pop())
        return True

    def redo(self) -> bool:
        if not self._redo:
            return False
        self._undo.append(self.job.to_dict())
        self.job = Job.from_dict(self._redo.pop())
        return True

    @property
    def can_undo(self) -> bool:
        return bool(self._undo)

    @property
    def can_redo(self) -> bool:
        return bool(self._redo)

    # -- target ----------------------------------------------------------
    def _ensure_profile(self) -> None:
        if not self.job.profile_id or self.profiles.get(self.job.profile_id) is None:
            if not self.job.profile_id:
                self.job.profile_id = self.profiles.default().id

    @property
    def profile(self) -> Optional[MachineProfile]:
        return self.profiles.get(self.job.profile_id)

    def _remember_tool_table(self) -> None:
        """Record the tool table this job was last planned with in ``ui``
        (not part of the job's identity), so reopening the job plans with
        it again instead of opening with no tools."""
        src = self.tools.source if self.tools else ""
        if src and os.path.isfile(src):
            if not isinstance(getattr(self.job, "ui", None), dict):
                self.job.ui = {}
            self.job.ui["tool_table"] = os.path.abspath(src)

    def tool_table_hint(self, examples_table: str = "") -> str:
        """The tool table to load when this job opens: the one it was saved
        with, or (for a job saved from a bundled example whose install moved)
        the example table; "" when none is known or it is gone."""
        ui = self.job.ui if isinstance(getattr(self.job, "ui", None), dict) else {}
        path = ui.get("tool_table") or ""
        if path and os.path.isfile(path):
            return path
        parts = path.replace("\\", "/").split("/")
        if examples_table and parts[-2:] == ["examples", "tool.tbl"] \
                and os.path.isfile(examples_table):
            return examples_table
        return ""

    def load_tools(self, path: str) -> ToolSnapshot:
        units = self.profile.machine_units if self.profile else "inch"
        self.tools = read_table(path, units)
        return self.tools

    def record_tool(self, op) -> None:
        """Remember the tool data an operation is programmed with."""
        rec = self.tools.get(op.tool) if self.tools else None
        op.tool_seen = rec.as_seen() if rec else None

    # -- planning, validation, generation --------------------------------
    def plan(self, only=None) -> ProgramPlan:
        return plan_job(self.job, self.profile or self.profiles.default(), self.tools, only)

    def check(self, only=None) -> tuple:
        plan = self.plan(only)
        return plan, validate(self.job, self.profile, self.tools, plan)

    def accept(self, finding) -> None:
        if finding.severity != APPROVAL:
            raise ValueError("only approvals can be accepted")
        self.checkpoint()
        self.job.approvals = [a for a in self.job.approvals
                              if (a.code, a.subject) != (finding.code, finding.subject)]
        self.job.approvals.append(Approval(code=finding.code, subject=finding.subject,
                                           inputs=finding.inputs))

    def post_program(self, units: str):
        """Post the current job without writing anything: (plan, PostResult).
        The revision is the one the next write would carry, so the text is
        byte for byte what Save writes."""
        if units not in ("inch", "mm"):
            raise ValueError("output units must be inch or mm")
        plan, findings = self.check()
        blocking = [f for f in findings if f.blocking]
        if blocking:
            raise GenerationBlocked(blocking)
        post = get_post(self.profile.post)
        if post is None:
            raise GenerationBlocked([])
        revision = int((self.job.generated or {}).get("revision", 0)) + 1
        return plan, post.encode(plan, units, revision)

    def program_written(self, path: str, units: str) -> bool:
        """True when `path` already holds this job's current program (same
        job, profile and units, file untouched since): Save can skip it."""
        gen = self.job.generated or {}
        if not gen or not os.path.exists(path):
            return False
        if os.path.abspath(gen.get("path") or "") != os.path.abspath(path) \
                or gen.get("units") != units \
                or gen.get("input_identity") != digest.job_identity(self.job) \
                or gen.get("profile") != self.profile.identity():
            return False
        with open(path, "rb") as fh:
            return digest.sha256(fh.read()) == gen.get("output_digest")

    def generate(self, path: str, units: str, overwrite: bool = False) -> GenerationResult:
        if units not in ("inch", "mm"):
            raise ValueError("output units must be inch or mm")
        plan, findings = self.check()
        blocking = [f for f in findings if f.blocking]
        if blocking:
            raise GenerationBlocked(blocking)
        prev = self.job.generated or {}
        if os.path.exists(path) and not overwrite:
            same_file = prev.get("path") and os.path.abspath(prev["path"]) == os.path.abspath(path)
            with open(path, "rb") as fh:
                current = digest.sha256(fh.read())
            if not (same_file and current == prev.get("output_digest")):
                raise OutputConflict(
                    f"{os.path.basename(path)} exists and is not the program this job last "
                    "generated (it may have been edited). Save As, overwrite or cancel.")
        revision = int(prev.get("revision", 0)) + 1
        post = get_post(self.profile.post)
        if post is None:
            raise GenerationBlocked([])
        result = post.encode(plan, units, revision)
        data = result.text.encode("utf-8")
        atomic_write(path, result.text)
        out_digest = digest.sha256(data)
        self.job.generated = {
            "revision": revision, "path": os.path.abspath(path), "units": units,
            "input_identity": digest.job_identity(self.job),
            "profile": self.profile.identity(), "post": result.post,
            "app_version": __version__, "output_digest": out_digest,
            "generated_at": _dt.datetime.now().astimezone().isoformat(timespec="seconds"),
            "line_map": result.line_map, "restart_candidates": result.restart_candidates,
            "move_lines": result.move_lines,
            "serials": _serials_used(plan),
        }
        return GenerationResult(path, out_digest, revision, units, plan, result.text)

    @staticmethod
    def from_text(text: str) -> "Workspace":
        import json
        job, report = job_from_data(json.loads(text))
        ws = Workspace(job)
        ws.report = report
        return ws


def _saved_state(job) -> str:
    """What Save writes, minus derived metadata: the job identity plus
    its approvals."""
    d = job.to_dict()
    for k in digest.DERIVED_KEYS:
        d.pop(k, None)
    return digest.sha256(digest.canonical(d))


def _serials_used(plan) -> dict:
    """feature id -> {start, blanks, first, last}: the serial numbers this
    program engraves, so the next run can carry on from them (A5)."""
    from convmill.geometry.text import text_for
    from convmill.planning.pipeline import serial_features
    out = {}
    for oid, ctx in plan.contexts.items():
        blanks = sorted({oc.placement_index for oc in plan.occurrences if oc.op_id == oid})
        if not blanks:
            continue
        for f in serial_features(ctx):
            fid = f.id.split("~")[0]
            n = max(blanks) + 1
            if fid in out and out[fid]["blanks"] >= n:
                continue
            out[fid] = {"start": f.params.serial.start, "blanks": n,
                        "first": text_for(f.params, 0), "last": text_for(f.params, n - 1)}
    return out
