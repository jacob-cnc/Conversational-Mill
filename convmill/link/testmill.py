"""A stand-in for the mill GUI's side of the link (P2 exit: "Demonstrate
Send to Edit using the test adapter without loading or starting anything").

It publishes an endpoint, answers snapshot requests with a tool table, and
answers open_for_review the way the mill's Edit tab must: recheck the file
on disk against the offered digest, keep unsaved edits, refuse while busy,
and report what it accepted. It never loads or starts a program: its
snapshot's ``program`` stays as it was.

    python -m convmill.link.testmill --tools tool.tbl [--units inch]
        [--unsaved] [--busy] [--decline] [--endpoint FILE]
"""

from __future__ import annotations

import argparse
import datetime as _dt
import hashlib
import sys
import threading

from convmill.link.peer import MillServer


def _now() -> str:
    return _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds")


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class TestMill:
    __test__ = False                # not a pytest class

    def __init__(self, tool_text: str = "", tool_path: str = "", units: str = "inch",
                 machine_id: str = "industry-mill-3040", endpoint=None, log=print):
        self.units, self.machine_id = units, machine_id
        self.tool_table = ({"text": tool_text, "digest": _sha(tool_text.encode("utf-8")),
                            "path": tool_path} if tool_text else None)
        self.edit = None              # what the Edit tab shows (never loaded)
        self.unsaved = False          # pretend the operator has unsaved Edit changes
        self.busy = False             # pretend a program is running
        self.decline = False          # pretend the operator says no
        self.reviews = []             # every open_for_review body received
        self.focused = threading.Event()
        self.log = log
        self.server = MillServer("Test mill", "0", self._message, self._connect,
                                 lambda reason: self.log(f"CAM disconnected: {reason}"),
                                 endpoint)

    def start(self) -> "TestMill":
        port = self.server.start()
        self.log(f"test mill listening on 127.0.0.1:{port}, endpoint {self.server.endpoint}")
        return self

    def stop(self) -> None:
        self.server.stop()

    def snapshot(self) -> dict:
        return {"machine_id": self.machine_id, "machine_units": self.units,
                "interp": "running" if self.busy else "idle", "tool_table": self.tool_table,
                "program": None, "edit": self.edit, "taken_at": _now()}

    def _connect(self, conn) -> None:
        self.log(f"CAM connected: {conn.peer_hello['app']} {conn.peer_hello['app_version']}")

    def _message(self, conn, msg) -> None:
        kind, body = msg["kind"], msg["body"]
        if kind == "request_snapshot":
            conn.send("snapshot", self.snapshot(), re=msg["seq"])
        elif kind == "focus":
            self.log("focus requested")
            self.focused.set()
        elif kind == "open_for_review":
            self.reviews.append(body)
            result = self.review(body)
            self.log(f"review {body['program']['path']}: {result['outcome']} "
                     f"{result['reason'] or ''}".rstrip())
            conn.send("review_result", result, re=msg["seq"])
            if result["outcome"] == "accepted":
                conn.send("snapshot", self.snapshot())

    def review(self, body: dict) -> dict:
        prog = body["program"]

        def no(reason, text):
            return {"request": body["request"], "outcome": "rejected", "accepted": None,
                    "reason": reason, "message": text}
        try:
            with open(prog["path"], "rb") as fh:
                actual = _sha(fh.read())
        except OSError as e:
            return no("unreadable", f"Cannot read the program: {e}")
        if actual != prog["digest"]:
            return no("stale", "The file changed after CAM offered it. Generate again.")
        target = body["target"]
        if target["post"] != "linuxcnc" or target.get("machine_id", self.machine_id) \
                != self.machine_id:
            return no("target_mismatch", f"The program is for {target.get('machine_id') or "
                                         f"target['profile_id']} ({target['post']}), this is "
                                         f"{self.machine_id}.")
        if self.busy:
            return no("busy", "A program is running. Try again when the machine is idle.")
        if self.unsaved:
            return no("unsaved_edit", "Edit has unsaved changes. They were kept; save or "
                                      "discard them, then send again.")
        if self.decline:
            return no("declined", "The operator declined the program.")
        self.edit = {"path": prog["path"], "digest": actual, "dirty": False}
        return {"request": body["request"], "outcome": "accepted",
                "accepted": {"path": prog["path"], "digest": actual},
                "reason": None, "message": "Opened in Edit for review. Not loaded."}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m convmill.link.testmill")
    ap.add_argument("--tools", help="LinuxCNC tool table to offer")
    ap.add_argument("--units", choices=("inch", "mm"), default="inch")
    ap.add_argument("--unsaved", action="store_true", help="refuse: unsaved Edit changes")
    ap.add_argument("--busy", action="store_true", help="refuse: program running")
    ap.add_argument("--decline", action="store_true", help="refuse: operator declines")
    ap.add_argument("--endpoint", help="endpoint file (default: the mill's usual one)")
    a = ap.parse_args(argv)
    text = ""
    if a.tools:
        with open(a.tools, encoding="utf-8", errors="replace") as fh:
            text = fh.read()
    mill = TestMill(text, a.tools or "", a.units, endpoint=a.endpoint)
    mill.unsaved, mill.busy, mill.decline = a.unsaved, a.busy, a.decline
    mill.start()
    print("Ctrl+C to stop.", flush=True)
    try:
        threading.Event().wait()
    except KeyboardInterrupt:
        pass
    finally:
        mill.stop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
