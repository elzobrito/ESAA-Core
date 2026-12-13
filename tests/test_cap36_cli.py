"""Compare CLI admission with actual transitions in independent processes."""

import json
import os
import subprocess
import sys
from pathlib import Path

from test_dispatch_next_command import workspace as workspace


def test_capability_cycle(workspace):
    root = workspace.root
    env = {k: v for k, v in os.environ.items() if not k.startswith("ESAA_")}
    env["PYTHONPATH"] = str(Path(__file__).resolve().parents[1] / "src")
    base = [sys.executable, "-m", "esaa", "--root", str(root), "--runner", "codex"]

    def call(*args, payload=None, rc=0):
        p = subprocess.run(
            [*base, *args],
            input=json.dumps(payload) if payload else "",
            capture_output=True,
            env=env,
            text=True,
            timeout=60,
        )
        assert p.returncode == rc, (p.stdout, p.stderr)
        return json.loads(p.stderr if rc else p.stdout)

    def predict(actor, action, payload=None):
        args = ["capabilities", "--actor", actor, "--operation", action, "--task-id", "A"]
        if payload:
            args.extend(["--candidate", "-"])
        log = root / ".roadmap/activity.jsonl"
        before = log.read_bytes()
        r = call(*args, payload=payload)
        assert before == log.read_bytes()
        assert r["can_execute"] == (r["authorization"] == "allowed")
        return r

    owner = "agent-impl"
    reviewer = "agent-qa"
    workspace.create_task("A", "impl", "Example", outputs=["src/a.txt"])
    assert call("capabilities")["authorization"] == "unknown"
    first = predict(owner, "claim")
    assert first["proof"] == "dry_run"
    workspace.create_task("B", "impl", "Changed revision")
    claim = ["claim", "A", "--actor", owner]
    refused = call("--if-context", first["context_token"], *claim, rc=1)
    assert refused["error_code"] == "STALE_STATE_HASH"
    fresh = predict(owner, "claim")
    assert call("--if-context", fresh["context_token"], *claim)["status"] == "accepted"
    delivery = dict(
        activity_event=dict(
            action="complete", task_id="A", prior_status="in_progress", verification={"checks": ["unit"]}
        ),
        file_updates=[dict(path="src/a.txt", content="test delivery")],
    )
    assert predict(owner, "complete")["authorization"] == "conditional"
    denied = predict("agent-other", "complete", delivery)
    assert not denied["can_execute"]
    error = call("submit", "-", "--actor", "agent-other", "--dry-run", payload=delivery, rc=1)
    assert denied["error_code"] == error["error_code"] == "LOCK_VIOLATION"

    def submit(actor, action, payload):
        caps = predict(actor, action, payload)
        assert caps["can_execute"] and "file_updates" not in json.dumps(caps)
        assert (
            call("--if-context", caps["context_token"], "submit", "-", "--actor", actor, payload=payload)[
                "status"
            ]
            == "accepted"
        )

    submit(owner, "complete", delivery)
    assert (root / "src/a.txt").read_text() == "test delivery"
    assert "decision" in predict(reviewer, "review")["missing_inputs"]
    decision = dict(
        activity_event=dict(
            task_id="A", action="review", tasks=["A"], prior_status="review", decision="approve"
        )
    )
    submit(reviewer, "review", decision)
    assert call("state", "A")["task"]["status"] == "done"
    assert call("verify", "--full")["verify_status"] == "ok"
