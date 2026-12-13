import json
import os
import subprocess
import sys
from pathlib import Path

from test_dispatch_next_command import workspace as workspace


def test_lost_responses(workspace):
    root = workspace.root
    log = root / ".roadmap/activity.jsonl"
    env = {k: v for k, v in os.environ.items() if not k.startswith("ESAA_")}
    env["PYTHONPATH"] = str(Path(__file__).resolve().parents[1] / "src")
    base = [sys.executable, "-m", "esaa", "--root", str(root), "--runner", "codex"]

    def call(args, payload=None, lost=False, conflict=False):
        proc = subprocess.run(
            [*base, *args],
            input=json.dumps(payload) if payload else "",
            env=env,
            text=True,
            stdout=subprocess.DEVNULL if lost else subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=60,
        )
        if conflict:
            assert proc.returncode == 1 and json.loads(proc.stderr)["error_code"] == "REQUEST_CONFLICT"
            return
        assert proc.returncode == 0, proc.stderr
        if not lost:
            return json.loads(proc.stdout)

    def twice(args, payload=None):
        call(args, payload, lost=True)
        before = log.read_bytes()
        r = call(args, payload)
        assert r["status"] == "already_committed"
        assert r["events_appended"] == r["files_written"] == 0
        event = next(
            json.loads(line)
            for line in before.splitlines()
            if json.loads(line)["event_seq"] == r["original_event_seq"]
        )
        assert event["event_id"] == r["original_event_id"]
        assert before == log.read_bytes()

    twice(
        [
            "task",
            "create",
            "A",
            "--kind",
            "impl",
            "--title",
            "Test",
            "--output",
            "src/a",
            "--request-id",
            "create",
        ]
    )
    ctx = call(["dispatch-context", "A", "--actor", "agent-impl"])
    twice(
        [
            "--if-context",
            ctx["admission"]["context_token"],
            "claim",
            "A",
            "--actor",
            "agent-impl",
            "--request-id",
            "claim",
        ]
    )
    updates = [dict(path="src/a", content="first")]
    complete = [
        "complete",
        "A",
        "--actor",
        "agent-impl",
        "--check",
        "unit",
        "--file-updates",
        "-",
        "--request-id",
        "write",
    ]
    twice(complete, updates)
    twice(["review", "A", "--actor", "agent-qa", "--decision", "approve", "--request-id", "approve"])
    before = log.read_bytes()
    call(complete, [dict(path="src/a", content="other")], conflict=True)
    assert log.read_bytes() == before and (root / "src/a").read_text() == "first"
    call(["task", "create", "B", "--kind", "impl", "--title", "B"])
    twice(
        ["submit", "-", "--actor", "agent-impl", "--request-id", "second-claim"],
        dict(activity_event=dict(action="claim", task_id="B", prior_status="todo")),
    )
    assert call(["verify", "--full"])["verify_status"] == "ok"
