import json
import sys
from copy import deepcopy

import pytest
from test_dispatch_next_command import workspace as workspace

from esaa.cli import main
from esaa.dispatch import context_detail
from esaa.errors import ESAAError


def test_revision(workspace, capsys):
    s = workspace
    s.create_task("A", "impl", "A")
    c = s.dispatch_context("A")
    argv = c["next_command_argv"]
    assert argv[0] == sys.executable and c["admission"]["contract_version"]
    s.create_task("B", "impl", "B")
    assert main(argv[3:]) == 1
    assert json.loads(capsys.readouterr().err)["error_code"] == "STALE_STATE_HASH"
    assert s.task_state("A")["task"]["status"] == "todo"
    assert main(s.dispatch_context("A")["next_command_argv"][3:]) == 0


def test_cache(workspace):
    s = workspace
    s.create_task("A", "impl", "A")
    old = context_detail(s.dispatch_context("A"), "minimal")
    path = s.root / ".roadmap/AGENT_CONTRACT.yaml"
    path.write_text(path.read_text() + "\n# changed\n")
    for level in ("minimal", "operational", "diagnostic", "full"):
        c = context_detail(s.dispatch_context("A"), level, old["schema_sha256"])
        assert "schema_slice" in c and c["admission"]["requirements"]
        assert c["admission"]["context_token"] != old["admission"]["context_token"]


def test_locked_change(workspace, monkeypatch):
    s = workspace
    s.create_task("A", "impl", "A")
    ctx = s.dispatch_context("A")
    token = ctx["admission"]["context_token"]
    original = s._append_events_transactionally

    def change(*args, **kwargs):
        path = s.root / ".roadmap/agents_swarm.yaml"
        with path.open("a") as f:
            f.write("\n# drift\n")
        return original(*args, **kwargs)

    monkeypatch.setattr(s, "_append_events_transactionally", change)
    log = s.root / ".roadmap/activity.jsonl"
    before = log.read_bytes()
    with pytest.raises(ESAAError, match="dispatch-context"):
        s.submit(ctx["example_envelope"], "agent-impl", if_context=token)
    assert log.read_bytes() == before


def test_candidate(workspace, monkeypatch, capsys):
    s = workspace
    s.create_task("A", "impl", "A")
    s.claim_task("A", "agent-impl")
    payload = {
        "activity_event": {
            "task_id": "A",
            "action": "complete",
            "prior_status": "in_progress",
            "verification": {"checks": ["test"]},
        },
        "file_updates": [{"path": "src/file", "content": "abc"}],
    }
    path = s.root / "input.json"
    path.write_text(json.dumps(payload))
    assert main(["--root", str(s.root), "dispatch-context", "A", "--candidate", str(path)]) == 0
    ctx = json.loads(capsys.readouterr().out)
    token = ctx["admission"]["context_token"]
    other = deepcopy(payload)
    other["file_updates"][0]["content"] = "changed"
    with pytest.raises(ESAAError, match="dispatch-context"):
        s.submit(other, "agent-impl", if_context=token)
    assert not (s.root / "src/file").exists()
    import io

    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(payload)))
    assert main(ctx["next_command_argv"][3:]) == 0
    assert (s.root / "src/file").read_text() == "abc"
