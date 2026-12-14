"""Freeze a bounded CLI-only view for a separate, memory-free consumer."""

import json
import subprocess
import sys
from pathlib import Path

if __name__ != "__main__":
    from test_dispatch_next_command import workspace as workspace


def snapshot(cli, task, actor, root):
    def query(*args):
        run = subprocess.run(
            [*cli, "--root", str(root), "--runner", "codex", *args],
            capture_output=True,
            text=True,
            check=True,
            timeout=60,
        )
        return json.loads(run.stdout)

    flags = ["--task-id", task, "--actor", actor]
    state = query("state", task)
    resume = query("resume", *flags)
    doctor = query("doctor", *flags)
    ctx = query("dispatch-context", task, "--actor", actor)
    row = next(t for t in resume["tasks"] if t["task_id"] == task)
    if (
        len(
            {
                state["last_event_seq"],
                ctx["last_event_seq"],
                resume["last_event_seq"],
                query("state", task)["last_event_seq"],
            }
        )
        != 1
    ):
        raise RuntimeError("Workspace changed during observation")
    return {
        "task_id": task,
        "last_event_seq": state["last_event_seq"],
        "state": {k: state[k] for k in ("expected_action", "allowed_actions", "verify_status")},
        "dispatch-context": {k: ctx[k] for k in ("ready_to_submit", "next_operation", "missing_inputs")},
        "resume": {
            k: row.get(k)
            for k in (
                "status",
                "cycle_seq",
                "last_action",
                "last_action_seq",
                "last_review",
                "last_delivery",
                "effects",
                "recorded_runs",
                "candidate_verified",
            )
        },
        "doctor": {
            "operations": doctor["operations"],
            "review_separation": doctor["capabilities"]["review_separation"],
            "identity_mode": doctor["capabilities"]["identity_mode"],
        },
    }


def test_consumer(workspace, monkeypatch):
    s = workspace
    s.create_task("A", "impl", "Test", outputs=["src/a"], request_id="a")
    s.claim_task("A", "agent-impl", request_id="b")
    s.complete_task(
        "A", "agent-impl", ["claimed green"], file_updates=[dict(path="src/a", content="a")], request_id="c"
    )
    s.review_task("A", "agent-qa", "approve", request_id="d")
    monkeypatch.setenv("PYTHONPATH", str(Path(__file__).resolve().parents[1] / "src"))
    log = s.root / ".roadmap/activity.jsonl"
    before = log.read_bytes()
    data = snapshot([sys.executable, "-m", "esaa"], "A", "agent-impl", s.root)
    assert log.read_bytes() == before
    assert data["state"]["expected_action"] == "none"
    assert data["resume"]["last_review"]["decision"] == "approve"
    assert data["resume"]["effects"][0]["state"] == "applied"
    assert not data["resume"]["recorded_runs"]
    assert data["doctor"]["operations"]["verification run"]["reason"] == "VERIFICATION_NOT_ENABLED"


if __name__ == "__main__":
    print(json.dumps(snapshot([sys.argv[1]], sys.argv[3], sys.argv[4], sys.argv[2]), ensure_ascii=False))
