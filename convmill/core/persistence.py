"""Job files: load with migration, atomic save (A3, project-portability.md).

A newer schema opens read-only for inspection. Unknown fields and unknown
operation kinds survive a save. Older schemas migrate in memory; the file on
disk is untouched until an explicit save.
"""

from __future__ import annotations

import json
import os
import tempfile
from dataclasses import dataclass, field

from convmill.core.model import SCHEMA, SCHEMA_VERSION, Job

MIGRATIONS: dict = {}       # version -> fn(dict) -> dict (to version + 1)


class JobFileError(ValueError):
    pass


@dataclass
class LoadReport:
    path: str = ""
    read_only: bool = False
    migrated_from: int = 0
    notes: list = field(default_factory=list)


def job_from_data(data: dict, path: str = "") -> tuple:
    report = LoadReport(path=path)
    env = data.get("envelope") if isinstance(data, dict) else None
    if isinstance(env, dict) and env.get("product") and env.get("product") != "conversational-mill":
        # The lathe's job files carry an envelope naming the product.
        what = env.get("product", "").replace("-", " ").title()
        raise JobFileError(f"this is a {what} job ({env.get('machine_type') or 'another machine'}); "
                           "open it in that application")
    if not isinstance(data, dict) or data.get("schema") != SCHEMA:
        raise JobFileError("not a Conversational Mill job file")
    version = data.get("schema_version")
    if not isinstance(version, int) or version < 1:
        raise JobFileError("job file has no valid schema version")
    if version > SCHEMA_VERSION:
        report.read_only = True
        report.notes.append(f"Saved by a newer version (schema {version}); opened for "
                            "inspection only. Save As would drop newer features.")
    while version < SCHEMA_VERSION:
        step = MIGRATIONS.get(version)
        if step is None:
            raise JobFileError(f"no migration from schema {version}")
        data = step(data)
        report.migrated_from = report.migrated_from or version
        version += 1
        report.notes.append(f"Migrated from schema {version - 1} in memory")
    job = Job.from_dict(data)
    for op in job.operations:
        if op.spec is None:
            report.notes.append(f"{op.name or op.id}: toolpath type {op.kind!r} is not "
                                "supported by this version; kept unchanged")
    return job, report


def load_job(path: str) -> tuple:
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
    except json.JSONDecodeError as e:
        raise JobFileError(f"invalid JSON: {e}") from e
    return job_from_data(data, path)


def dumps(job: Job) -> str:
    return json.dumps(job.to_dict(), indent=2, ensure_ascii=False, allow_nan=False) + "\n"


def atomic_write(path: str, text: str) -> None:
    folder = os.path.dirname(os.path.abspath(path)) or "."
    fd, tmp = tempfile.mkstemp(prefix=".tmp-", dir=folder)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def save_job(job: Job, path: str) -> None:
    from convmill import __version__
    job.app_version = __version__
    atomic_write(path, dumps(job))
