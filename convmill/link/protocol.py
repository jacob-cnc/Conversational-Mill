"""Link messages, version 1 (review-decisions.md C1/C2; architecture A8).

Every message is one JSON object::

    {"proto": "convmill-link", "v": 1, "kind": "...", "seq": 7, "re": 3,
     "body": {...}}

``seq`` counts up per sender; ``re`` is the ``seq`` being answered (or
null). Only the six kinds below exist. A receiver drops the connection on a
malformed message or a different major version, and both sides keep their
drafts (an offline CAM stays fully usable).

Kinds, sender, body:

hello (both, first message after authentication)
    role "cam"|"mill", app, app_version, pid
request_snapshot (cam)
    {}
snapshot (mill, on request and whenever it changes)
    machine_id, machine_units "inch"|"mm", interp "idle"|"running"|"paused"|"unknown",
    tool_table {text, digest, path} or null, program {path, digest} or null (loaded),
    edit {path, digest, dirty} or null (the Edit tab), taken_at (ISO time)
open_for_review (cam)
    request (unique id), program {path, digest, revision, units},
    job {path, identity}, target {profile_id, profile_identity, post},
    restart_candidates (list, may be empty) and restart_omitted (bool)
review_result (mill, once per open_for_review)
    request, outcome "accepted"|"rejected", accepted {path, digest} or null,
    reason (one of REASONS) or null, message (for the operator)
focus (both)
    {}  bring the receiver's window to the front
"""

from __future__ import annotations

PROTOCOL = "convmill-link"
VERSION = 1
MAX_FRAME = 1 << 20          # bytes of JSON per message

KINDS = ("hello", "request_snapshot", "snapshot", "open_for_review", "review_result", "focus")
SENDERS = {"hello": ("cam", "mill"), "request_snapshot": ("cam",), "snapshot": ("mill",),
           "open_for_review": ("cam",), "review_result": ("mill",), "focus": ("cam", "mill")}
REASONS = (
    "stale",            # the file on disk no longer has the offered digest
    "unreadable",       # missing or unreadable file
    "unsaved_edit",     # Edit has unsaved changes; they were kept, nothing opened
    "busy",             # a program is running or paused
    "target_mismatch",  # program is for another machine or units
    "unsupported",      # fails the mill's G-code subset check
    "declined",         # the operator said no
)

_STR, _INT, _BOOL, _LIST, _DICT = str, int, bool, list, dict
_OPT = object()              # marker: the value may be null

# field -> type, or (type, _OPT) when null is allowed
_BODIES = {
    "hello": {"role": _STR, "app": _STR, "app_version": _STR, "pid": _INT},
    "request_snapshot": {},
    "snapshot": {"machine_id": _STR, "machine_units": _STR, "interp": _STR,
                 "tool_table": (_DICT, _OPT), "program": (_DICT, _OPT),
                 "edit": (_DICT, _OPT), "taken_at": _STR},
    "open_for_review": {"request": _STR, "program": _DICT, "job": _DICT, "target": _DICT,
                        "restart_candidates": _LIST, "restart_omitted": _BOOL},
    "review_result": {"request": _STR, "outcome": _STR, "accepted": (_DICT, _OPT),
                      "reason": (_STR, _OPT), "message": _STR},
    "focus": {},
}
_NESTED = {
    ("snapshot", "tool_table"): {"text": _STR, "digest": _STR, "path": _STR},
    ("snapshot", "program"): {"path": _STR, "digest": _STR},
    ("snapshot", "edit"): {"path": _STR, "digest": _STR, "dirty": _BOOL},
    ("open_for_review", "program"): {"path": _STR, "digest": _STR, "revision": _INT,
                                     "units": _STR},
    ("open_for_review", "job"): {"path": _STR, "identity": _STR},
    ("open_for_review", "target"): {"profile_id": _STR, "profile_identity": _STR,
                                    "post": _STR},
    ("review_result", "accepted"): {"path": _STR, "digest": _STR},
}
_CHOICES = {
    ("hello", "role"): ("cam", "mill"),
    ("snapshot", "machine_units"): ("inch", "mm"),
    ("snapshot", "interp"): ("idle", "running", "paused", "unknown"),
    ("open_for_review", "program", "units"): ("inch", "mm"),
    ("review_result", "outcome"): ("accepted", "rejected"),
    ("review_result", "reason"): REASONS,
}


class ProtocolError(ValueError):
    """A message that does not follow this contract."""


def message(kind: str, body: dict, seq: int, re=None) -> dict:
    """A checked message ready to send."""
    msg = {"proto": PROTOCOL, "v": VERSION, "kind": kind, "seq": seq, "re": re, "body": body}
    validate(msg)
    return msg


def validate(msg, sender: str = "") -> dict:
    """Raises ProtocolError unless ``msg`` is a valid message (from
    ``sender``, "cam" or "mill", when given). Unknown extra body keys are
    allowed so minor additions stay compatible; missing or mistyped ones
    are not."""
    if not isinstance(msg, dict):
        raise ProtocolError("message is not an object")
    if msg.get("proto") != PROTOCOL:
        raise ProtocolError("not a convmill-link message")
    if msg.get("v") != VERSION:
        raise ProtocolError(f"version {msg.get('v')!r}, expected {VERSION}")
    kind = msg.get("kind")
    if kind not in KINDS:
        raise ProtocolError(f"unknown kind {kind!r}")
    if sender and sender not in SENDERS[kind]:
        raise ProtocolError(f"{sender} may not send {kind}")
    if not _is(msg.get("seq"), _INT) or (msg.get("re") is not None and not _is(msg["re"], _INT)):
        raise ProtocolError("seq/re must be integers")
    body = msg.get("body")
    if not isinstance(body, dict):
        raise ProtocolError("body is not an object")
    _check(kind, (kind,), body, _BODIES[kind])
    return msg


def _is(value, typ) -> bool:
    if typ is _INT:
        return isinstance(value, int) and not isinstance(value, bool)
    return isinstance(value, typ)


def _check(kind, path, body, spec):
    for name, typ in spec.items():
        optional = isinstance(typ, tuple)
        typ = typ[0] if optional else typ
        where = ".".join(path + (name,))
        if name not in body:
            raise ProtocolError(f"{where} missing")
        value = body[name]
        if value is None and optional:
            continue
        if not _is(value, typ):
            raise ProtocolError(f"{where} has the wrong type")
        choices = _CHOICES.get(path + (name,))
        if choices and value not in choices:
            raise ProtocolError(f"{where} = {value!r} is not one of {', '.join(choices)}")
        nested = _NESTED.get((kind, name)) if len(path) == 1 else None
        if nested:
            _check(kind, path + (name,), value, nested)
