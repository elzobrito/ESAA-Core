import pytest
from test_agent_05 import query
from test_dispatch_next_command import workspace as workspace

from esaa.service import ESAAService


@pytest.mark.parametrize("mode", ["normal", "race", "failed"])
def test_inline(workspace, capsys, monkeypatch, mode):
    workspace.create_task("A", "impl", "Claim")

    def other(*args):
        if mode == "race":
            return {"last_event_seq": -1}
        raise OSError()

    if mode != "normal":
        monkeypatch.setattr(ESAAService, "dispatch_context", other)
    r = query(workspace.root, capsys, "claim", "A", "--actor", "agent-impl", "--include-context")
    assert r["committed"] and r["events_appended"] == 1 and r["projection_hash_sha256"]
    if mode == "normal":
        assert r["next_context"] == workspace.dispatch_context("A")
    else:
        assert r["context_error"] and "next_context" not in r
