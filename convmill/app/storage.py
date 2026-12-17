"""Local application data: user profiles, save history and recovery.

History and recovery are keyed by job identity plus file location, so two
projects with the same file name never share slots. Autosave never consumes
a history slot, never writes the job file and never touches NGC.
"""

from __future__ import annotations

import datetime as _dt
import hashlib
import os
import shutil
import sys

HISTORY_KEEP = 10


def data_dir() -> str:
    override = os.environ.get("CONVMILL_DATA")
    if override:
        return override
    if sys.platform.startswith("win"):
        base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~\\AppData\\Local")
        return os.path.join(base, "ConversationalMill")
    base = os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share")
    return os.path.join(base, "conversational-mill")


def profiles_dir() -> str:
    return os.path.join(data_dir(), "profiles")


def _key(job_id: str, path: str) -> str:
    where = os.path.abspath(path) if path else "unsaved"
    return f"{job_id}-{hashlib.sha1(where.encode()).hexdigest()[:8]}"


def _stamp() -> str:
    return _dt.datetime.now().strftime("%Y%m%d-%H%M%S-%f")


def record_history(job_id: str, path: str, keep: int = HISTORY_KEEP) -> None:
    """Copy the just-saved file into the history folder, keeping ``keep``."""
    if not path or not os.path.isfile(path):
        return
    folder = os.path.join(data_dir(), "history", _key(job_id, path))
    os.makedirs(folder, exist_ok=True)
    shutil.copy2(path, os.path.join(folder, f"{_stamp()}.json"))
    entries = sorted(os.listdir(folder))
    for old in entries[:-keep] if keep > 0 else entries:
        os.unlink(os.path.join(folder, old))


def history(job_id: str, path: str) -> list:
    folder = os.path.join(data_dir(), "history", _key(job_id, path))
    if not os.path.isdir(folder):
        return []
    return [os.path.join(folder, n) for n in sorted(os.listdir(folder), reverse=True)]


def recovery_path(job_id: str, path: str) -> str:
    return os.path.join(data_dir(), "recovery", f"{_key(job_id, path)}.json")


def write_recovery(job_id: str, path: str, text: str) -> str:
    from convmill.core.persistence import atomic_write
    target = recovery_path(job_id, path)
    os.makedirs(os.path.dirname(target), exist_ok=True)
    atomic_write(target, text)
    return target


def clear_recovery(job_id: str, path: str) -> None:
    try:
        os.unlink(recovery_path(job_id, path))
    except OSError:
        pass


def pending_recoveries() -> list:
    folder = os.path.join(data_dir(), "recovery")
    if not os.path.isdir(folder):
        return []
    return [os.path.join(folder, n) for n in sorted(os.listdir(folder)) if n.endswith(".json")]
