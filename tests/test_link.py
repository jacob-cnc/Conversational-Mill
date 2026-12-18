"""Live link: contract, authentication and Send to Edit against the test mill."""

import json
import socket
import threading

import pytest

from convmill.app import handoff
from convmill.link import protocol, transport
from convmill.link.peer import CamClient
from convmill.link.testmill import TestMill

import os

EXAMPLES = os.path.join(os.path.dirname(__file__), "..", "convmill", "examples")
with open(os.path.join(EXAMPLES, "tool.tbl"), encoding="utf-8") as _fh:
    TOOLS = _fh.read()


def test_contract_rejects_bad_messages():
    ok = protocol.message("focus", {}, 1)
    assert protocol.validate(ok, "cam")
    for bad in ({**ok, "v": 2}, {**ok, "kind": "load_program"}, {**ok, "seq": True},
                {**ok, "kind": "snapshot"}):
        with pytest.raises(protocol.ProtocolError):
            protocol.validate(bad)
    with pytest.raises(protocol.ProtocolError):           # CAM may not answer reviews
        protocol.validate(protocol.message("review_result", {
            "request": "r", "outcome": "accepted", "accepted": {"path": "p", "digest": "d"},
            "reason": None, "message": ""}, 2), "cam")
    with pytest.raises(protocol.ProtocolError):
        protocol.message("review_result", {"request": "r", "outcome": "rejected",
                                           "accepted": None, "reason": "because",
                                           "message": ""}, 3)


class _Waiter:
    def __init__(self):
        self.msgs, self.states = [], []
        self.cv = threading.Condition()

    def msg(self, m):
        with self.cv:
            self.msgs.append(m)
            self.cv.notify_all()

    def state(self, s, detail):
        with self.cv:
            self.states.append(s)
            self.cv.notify_all()

    def wait(self, pred, timeout=5.0):
        with self.cv:
            assert self.cv.wait_for(pred, timeout), (self.states, self.msgs)


@pytest.fixture
def linked(tmp_path):
    ep = str(tmp_path / "link" / "mill.json")
    mill = TestMill(TOOLS, "/sim/tool.tbl", endpoint=ep, log=lambda *_: None).start()
    w = _Waiter()
    cam = CamClient("test", w.msg, w.state, endpoint=ep, retry=0.1)
    cam.start()
    yield mill, cam, w
    cam.stop()
    mill.stop()


def test_send_to_edit_round_trip(linked, tmp_path):
    from test_core import bracket
    mill, cam, w = linked
    w.wait(lambda: any(m["kind"] == "snapshot" for m in w.msgs))
    ws = bracket()
    assert handoff.apply_snapshot(ws, w.msgs[-1]["body"])
    assert ws.tools.connected and ws.tools.get(5) is not None
    with pytest.raises(handoff.NotSendable):
        handoff.review_request(ws)                        # nothing generated yet
    for f in ws.check()[1]:
        if f.severity == "approval":
            ws.accept(f)
    ws.save(str(tmp_path / "b.cmj"))
    ws.generate(str(tmp_path / "b.ngc"), "inch")
    ws.save()
    body = handoff.review_request(ws)
    assert body["target"]["post"] == "linuxcnc"           # an id, not the post record
    assert body["target"]["machine_id"] == "industry-mill-3040"
    mill.unsaved = True
    cam.send("open_for_review", body)
    w.wait(lambda: any(m["kind"] == "review_result" for m in w.msgs))
    res = [m for m in w.msgs if m["kind"] == "review_result"][-1]["body"]
    assert (res["outcome"], res["reason"]) == ("rejected", "unsaved_edit")
    assert mill.edit is None                              # unsaved edits kept
    mill.unsaved = False
    body = handoff.review_request(ws)
    cam.send("open_for_review", body)
    w.wait(lambda: sum(m["kind"] == "review_result" for m in w.msgs) == 2)
    res = [m for m in w.msgs if m["kind"] == "review_result"][-1]["body"]
    assert res["outcome"] == "accepted" and res["accepted"]["digest"] == body["program"]["digest"]
    assert mill.snapshot()["program"] is None             # opened for review, never loaded
    (tmp_path / "b.ngc").write_text("M2\n")               # edited outside CAM
    with pytest.raises(handoff.NotSendable):
        handoff.review_request(ws)


def test_wrong_secret_is_refused(linked, tmp_path):
    mill, cam, w = linked
    w.wait(lambda: "connected" in w.states)
    ep = transport.read_endpoint(mill.server.endpoint)
    with socket.create_connection((ep["host"], ep["port"])) as s:
        with pytest.raises(transport.LinkClosed):
            transport.client_handshake(s, transport.new_secret())
    assert cam.connected                                  # the real CAM is unaffected


def test_cam_goes_offline_and_reconnects(tmp_path):
    ep = str(tmp_path / "mill.json")
    w = _Waiter()
    cam = CamClient("test", w.msg, w.state, endpoint=ep, retry=0.1)
    cam.start()
    w.wait(lambda: "offline" in w.states)                 # no mill yet
    mill = TestMill(TOOLS, endpoint=ep, log=lambda *_: None).start()
    w.wait(lambda: "connected" in w.states)
    mill.stop()
    w.wait(lambda: w.states[-1] == "offline")
    mill = TestMill(TOOLS, endpoint=ep, log=lambda *_: None).start()
    w.wait(lambda: w.states.count("connected") == 2)
    cam.send("focus", {})
    assert mill.focused.wait(3)
    cam.stop()
    mill.stop()
    assert not (tmp_path / "mill.json").exists()
    json.dumps(w.states)
