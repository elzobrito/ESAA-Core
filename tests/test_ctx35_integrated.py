"""Run each CLI call in a fresh process. No imports from the product."""

import json
import os
import subprocess
import sys


def test_dispatch_from_fresh_processes(tmp_path):
    root = tmp_path / "demo project"
    base = [sys.executable, "-m", "esaa", "--root", str(root), "--runner", "codex"]
    env = {k: v for k, v in os.environ.items() if not k.startswith("ESAA_")}
    log = root / ".roadmap/activity.jsonl"

    def call(*args, payload=None, command=None):
        proc = subprocess.run(
            command or [*base, *args],
            input=json.dumps(payload) if payload else "",
            env=env,
            text=True,
            capture_output=True,
            timeout=60,
        )
        assert proc.returncode == 0, proc.stderr
        return json.loads(proc.stdout)

    def context(task, actor, candidate=None):
        before = log.read_bytes()
        args = ["dispatch-context", task, "--actor", actor, "--detail", "minimal"]
        if candidate:
            args.extend(["--candidate", "-"])
        c = call(*args, payload=candidate)
        assert before == log.read_bytes()
        assert c["admission"]["actor"] == actor
        assert c["next_command_argv"] == c["admission"]["argv"]
        if c["admission"]["status"] != "ready":
            assert not c["next_command_argv"]
        return c

    def commit(ctx, candidate=None):
        assert ctx["admission"]["status"] == "ready"
        argv = ctx["next_command_argv"]
        assert argv[: len(base)] == base and "--if-context" in argv
        assert argv[len(base) + 2] in {"claim", "submit"}
        result = call(command=argv, payload=candidate)
        assert result["status"] == "accepted"
        assert result["last_event_seq"] > ctx["last_event_seq"]

    call("bootstrap", "--profile", "public")
    call("init")
    call(
        "task",
        "create",
        "A",
        "--kind",
        "impl",
        "--title",
        "Write text",
        "--output",
        "src/result.txt",
        "--required-review-mode",
        "functional",
    )
    call("task", "create", "B", "--kind", "impl", "--title", "Dependent", "--depends-on", "A")
    actor = "agent-impl"
    assert context("B", actor)["admission"]["status"] == "blocked"
    commit(context("A", actor))
    active = context("A", actor)
    assert active["task"]["assigned_to"] == actor and active["boundaries"]["forbidden_write"]
    assert "candidate" in active["missing_inputs"]
    update = {
        "activity_event": {
            "task_id": "A",
            "action": "complete",
            "prior_status": "in_progress",
            "verification": {"checks": ["checked candidate text"]},
        },
        "file_updates": [{"path": "src/result.txt", "content": "ready"}],
    }
    assert update["file_updates"][0]["content"] == "ready"
    commit(context("A", actor, update), update)
    assert (root / "src/result.txt").read_text() == "ready"
    review = context("A", "agent-qa")
    assert review["decision_required"] and not review["next_command_argv"]
    assert review["review_evidence"]["observed"][0]["artifact_verified"]
    decision = {
        "activity_event": {
            "task_id": "A",
            "action": "review",
            "prior_status": "review",
            "decision": "approve",
            "review_mode": "functional",
            "tasks": ["A"],
        }
    }
    commit(context("A", "agent-qa", decision), decision)
    assert context("A", "agent-qa")["admission"]["status"] == "terminal"
    assert context("B", actor)["ready_to_submit"]
    events = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]
    assert [e["action"] for e in events if e["action"] in {"claim", "complete", "review"}] == [
        "claim",
        "complete",
        "review",
    ]
    assert call("verify", "--full")["verify_status"] == "ok"
