"""Save state: what counts as unsaved work, and recovery drafts."""

import os

from conftest import EXAMPLES

from convmill.app import storage
from convmill.app.workspace import Workspace


def _bracket():
    ws = Workspace.open(os.path.join(EXAMPLES, "bracket.json"))
    ws.load_tools(os.path.join(EXAMPLES, "tool.tbl"))
    return ws


def test_accepting_an_approval_is_unsaved_work(tmp_path):
    ws = _bracket()
    path = str(tmp_path / "job.json")
    ws.save(path)
    assert not ws.dirty
    from convmill.core.model import Approval
    ws.job.approvals.append(Approval(code="reorder", subject="x", inputs="y"))
    assert ws.dirty                      # closing now must ask, or the approval is lost


def test_recovered_draft_is_dirty_and_remembers_its_file(tmp_path, monkeypatch):
    monkeypatch.setenv("CONVMILL_DATA", str(tmp_path / "data"))
    ws = _bracket()
    path = str(tmp_path / "job.json")
    ws.save(path)
    ws.job.name = "Edited bracket"
    storage.write_recovery(ws.job.id, ws.path, ws.recover_text())
    pending = storage.pending_recoveries()
    assert len(pending) == 1
    with open(pending[0], encoding="utf-8") as fh:
        rec = Workspace.recovered(fh.read())
    assert rec.dirty                     # never dropped silently on close
    assert rec.origin == path and rec.path == ""
    assert rec.job.name == "Edited bracket"
    assert "recovered_from" not in rec.job.ui      # not written back into the job
    rec.save(path)
    assert not rec.dirty and rec.origin == ""
    assert storage.pending_recoveries() == []


def test_recovery_of_a_never_saved_job(tmp_path, monkeypatch):
    monkeypatch.setenv("CONVMILL_DATA", str(tmp_path / "data"))
    ws = Workspace()
    ws.job.name = "Scratch"
    storage.write_recovery(ws.job.id, "", ws.recover_text())
    with open(storage.pending_recoveries()[0], encoding="utf-8") as fh:
        rec = Workspace.recovered(fh.read())
    assert rec.dirty and rec.origin == "" and rec.job.name == "Scratch"


def test_a_lathe_job_is_named_not_just_refused():
    import pytest
    from convmill.core.persistence import JobFileError, job_from_data
    lathe = {"envelope": {"product": "conversational-lathe", "schema": 1,
                          "machine_type": "lathe-2axis"}, "name": "Shaft"}
    with pytest.raises(JobFileError, match="Conversational Lathe job"):
        job_from_data(lathe)
