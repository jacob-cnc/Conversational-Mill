"""Send to Edit and mill snapshots, on the workspace (A8; link contract in
convmill/link/protocol.py).

``review_request`` builds the open_for_review body for the last generated
program, after checking the file still is what this job generated: CAM
never offers a file it cannot vouch for. ``apply_snapshot`` turns the
mill's tool table into the workspace's connected tool snapshot.
"""

from __future__ import annotations

import os
import uuid

from convmill.core import digest
from convmill.link.protocol import MAX_FRAME
from convmill.tools.table import parse_table

RESTART_BUDGET = MAX_FRAME // 2       # bytes of restart candidates sent inline


class NotSendable(RuntimeError):
    """Why the current output cannot be offered to Edit."""


def review_request(ws) -> dict:
    gen = ws.job.generated or {}
    path = gen.get("path")
    if not path:
        raise NotSendable("Generate the program first.")
    if ws.dirty or digest.job_identity(ws.job) != gen.get("input_identity"):
        raise NotSendable("The job changed since the program was generated. Generate again.")
    try:
        with open(path, "rb") as fh:
            actual = digest.sha256(fh.read())
    except OSError as e:
        raise NotSendable(f"Cannot read {path}: {e}") from None
    if actual != gen.get("output_digest"):
        raise NotSendable(f"{os.path.basename(path)} changed after it was generated "
                          "(edited outside CAM). Generate again.")
    profile = gen.get("profile") or {}
    post = gen.get("post") or {}
    if isinstance(post, str):                  # older job files
        post = {"id": post}
    restart = list(gen.get("restart_candidates") or [])
    omitted = len(digest.canonical(restart)) > RESTART_BUDGET
    return {
        "request": uuid.uuid4().hex,
        "program": {"path": os.path.abspath(path), "digest": actual,
                    "revision": int(gen.get("revision", 0)), "units": gen.get("units", "inch")},
        "job": {"path": os.path.abspath(ws.path) if ws.path else "",
                "identity": gen.get("input_identity", "")},
        "target": {"profile_id": str(profile.get("id", ws.job.profile_id or "")),
                   "profile_identity": digest.of(profile) if profile else "",
                   "post": str(post.get("id", "")),
                   "post_version": str(post.get("version", "")),     # extra key
                   # extra key (allowed by link v1): the mill compares it with its
                   # snapshot's machine_id; copies of a profile keep it
                   "machine_id": str(profile.get("machine_id")
                                     or (ws.profile.machine_id if ws.profile else ""))},
        "restart_candidates": [] if omitted else restart,
        "restart_omitted": omitted,
    }


def apply_snapshot(ws, body: dict) -> bool:
    """Use the mill's live tool table; True when the tools changed."""
    table = body.get("tool_table")
    if not table:
        return False
    old = ws.tools
    if old is not None and old.connected and old.digest == table["digest"]:
        return False
    snap = parse_table(table["text"], body.get("machine_units", "inch"),
                       source=f"mill: {table['path'] or 'tool table'}")
    snap.connected = True
    snap.digest = table["digest"]
    ws.tools = snap
    return True
