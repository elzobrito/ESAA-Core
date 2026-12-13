"""Simulate loss of responses by discarding stdout and starting a fresh CLI."""

import json
import os
import subprocess
import sys
from pathlib import Path

from test_verification_executor import ready
from test_verification_gate import attest


def test_restart_with_lost_verification_and_completion(contract_bundle, monkeypatch):
    root = contract_bundle
    svc, candidate = ready(root)
    attest(svc, candidate, monkeypatch)
    verification = candidate["activity_event"]["verification"]
    del verification["execution_id"]
    env = {k: v for k, v in os.environ.items() if not k.startswith("ESAA_")}
    env["PYTHONPATH"] = str(Path(__file__).resolve().parents[1] / "src")
    base = [sys.executable, "-m", "esaa", "--root", str(root), "--runner", "codex"]
    log = root / ".roadmap/activity.jsonl"

    def invoke(argv, payload=None, discard=False):
        p = subprocess.run(
            argv,
            input=json.dumps(payload) if payload else "",
            text=True,
            env=env,
            stdout=subprocess.DEVNULL if discard else subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=60,
        )
        assert p.returncode == 0, p.stderr
        return None if discard else json.loads(p.stdout)

    def read(actor="agent-impl", with_candidate=False):
        before = log.read_bytes()
        cmd = [*base, "resume", "--actor", actor, "--task-id", "T-C"]
        if with_candidate:
            cmd.extend(["--candidate", "-"])
        row = invoke(cmd, candidate if with_candidate else None)["tasks"][0]
        assert before == log.read_bytes()
        return row

    assert not read()["ready_to_submit"]
    recovered = read(with_candidate=True)
    assert recovered["candidate_verified"]
    verification["execution_id"] = recovered["candidate_patch"]["/activity_event/verification/execution_id"]
    argv = recovered["next_command_argv"]
    assert argv[: len(base)] == base and "--if-context" in argv
    invoke(argv, candidate, True)
    pending = read(with_candidate=True)
    assert pending["next_operation"] == "await_review" and not pending["next_command_argv"]
    assert pending["effects"][0]["state"] == "applied"
    invoke([*base, "review", "T-C", "--actor", "agent-qa", "--decision", "approve"], discard=True)
    assert read()["status"] == "done"
    assert read("agent-qa")["decision"] == "approve"
    events = [json.loads(line) for line in log.read_bytes().splitlines()]
    actions = [e["action"] for e in events if e["payload"].get("task_id") == "T-C"]
    for action in ("claim", "verification.run", "complete", "orchestrator.file.write", "review"):
        assert actions.count(action) == 1
    assert invoke([*base, "verify", "--full"])["verify_status"] == "ok"
