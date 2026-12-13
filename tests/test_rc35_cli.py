"""Recovery via CLI with disposable workspaces and no owner credentials."""

import json
import os
import subprocess
import sys
from pathlib import Path

from test_dispatch_next_command import workspace as workspace
from test_verification_executor import ready

from esaa.cli import main
from esaa.verification_results import result_digest


def test_resume_only_from_refreshed_context(workspace):
    root = workspace.root
    log = root / ".roadmap/activity.jsonl"
    env = {k: v for k, v in os.environ.items() if not k.startswith("ESAA_")}
    env["PYTHONPATH"] = str(Path(__file__).resolve().parents[1] / "src")

    def call(*args, exit_code=0):
        cmd = [sys.executable, "-m", "esaa", "--recovery", *args]
        p = subprocess.run(cmd, capture_output=True, text=True, env=env, timeout=60)
        assert p.returncode == exit_code, (p.stdout, p.stderr)
        return json.loads(p.stderr if exit_code == 1 else p.stdout)

    base = ["--root", str(root), "--runner", "codex"]
    workspace.create_task("A", "impl", "A")
    stale = call(*base, "dispatch-context", "A")["next_command_argv"]
    workspace.create_task("B", "impl", "B", depends_on=["A"])
    before = log.read_bytes()
    blocked = call(*base, "dispatch-context", "B")
    assert not blocked["next_command_argv"]
    req = next(r for r in blocked["admission"]["requirements"] if r["code"] == "DEPENDENCY_NOT_DONE")
    assert req["task_id"] == "A" and req["recovery"]["step"] == "wait_for_dependencies_done"
    rejection = call(*stale[3:], exit_code=1)
    assert rejection["error_code"] == "STALE_STATE_HASH"
    recovery = rejection["recovery"]
    assert recovery["strategy"] == "refresh" and not recovery["retryable"]
    assert recovery["operation"] == "dispatch-context"
    fresh = call(*base, recovery["operation"], "A")
    assert before == log.read_bytes()
    argv = fresh["next_command_argv"]
    assert argv != stale
    accepted = call(*argv[3:])
    assert accepted["status"] == "accepted" and "recovery" not in accepted
    claims = [json.loads(line) for line in log.read_bytes()[len(before) :].splitlines()]
    assert [e["payload"]["task_id"] for e in claims if e["action"] == "claim"] == ["A"]
    assert call(*base, "verify", "--full")["verify_status"] == "ok"


def test_verify_drift_and_corruption(workspace, capsys):
    workspace.create_task("A", "impl", "A")
    directory = workspace.root / ".roadmap"
    log = directory / "activity.jsonl"
    args = ["--root", str(workspace.root), "--recovery", "verify", "--full"]
    # Fault injection only in this isolated fixture.
    projection = directory / "roadmap.json"
    data = json.loads(projection.read_text())
    data["tasks"][0]["title"] = "drift"
    projection.write_text(json.dumps(data))
    assert main(args) == 2
    drift = json.loads(capsys.readouterr().out)
    assert drift["error_code"] == "PROJECTION_DRIFT"
    assert drift["recovery"]["strategy"] == "diagnose"
    damaged = log.read_bytes() + b"{broken\n"
    log.write_bytes(damaged)
    assert main(args) == 2
    broken = json.loads(capsys.readouterr().out)
    assert broken["error_code"] == "JSONL_INVALID"
    assert broken["recovery"]["strategy"] == "halt"
    assert broken["recovery"]["requires_human"]
    assert log.read_bytes() == damaged


def test_failed_check_preserves_digest_and_exit(contract_bundle, monkeypatch, capsys, tmp_path):
    svc, candidate = ready(contract_bundle)

    def fail(check, files):
        return dict(
            id=check["id"], image=check["image"], status="failed", stdout="failed", stderr="", exit_code=1
        )

    monkeypatch.setattr("esaa.verification_executor.execute_check", fail)
    path = tmp_path / "candidate.json"
    path.write_text(json.dumps(candidate))
    args = ["--root", str(svc.root), "--recovery", "verification"]
    assert main([*args, "run", "T-C", "--candidate", str(path), "--actor", "agent-impl"]) == 2
    streams = capsys.readouterr()
    run = json.loads(streams.out)
    assert result_digest(run) == run["result_sha256"]
    error = json.loads(streams.err)
    assert error["error_code"] == "VERIFICATION_FAILED"
    assert error["recovery"]["commit_state"] == "committed"
    assert not error["recovery"]["retryable"]
    assert main([*args, "result", run["run_id"]]) == 0
    read = capsys.readouterr()
    assert json.loads(read.out) == run
    assert json.loads(read.err)["recovery"]["commit_state"] == "read_only"


def test_committed_claim_recover_only_the_read(workspace, capsys, monkeypatch):
    workspace.create_task("A", "impl", "Claim")
    args = ["--root", str(workspace.root), "--runner", "codex", "--recovery"]

    def interrupt(*args):
        raise OSError("post-commit read failed")

    with monkeypatch.context() as m:
        m.setattr(type(workspace), "dispatch_context", interrupt)
        assert main([*args, "claim", "A", "--actor", "agent-impl", "--include-context"]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["committed"] and result["events_appended"] == 1
    assert result["context_error"] == "CONTEXT_UNAVAILABLE"
    hint = result["context_recovery"]
    assert hint["commit_state"] == "committed" and not hint["retryable"]
    assert hint["operation"] == "dispatch-context"
    log = workspace.root / ".roadmap/activity.jsonl"
    before = log.read_bytes()
    assert main([*args, hint["operation"], "A"]) == 0
    assert json.loads(capsys.readouterr().out)["expected_action"] == "complete"
    assert log.read_bytes() == before


def test_diagnostics_are_scoped_to_blocked_operations(workspace, capsys):
    args = ["--root", str(workspace.root), "--recovery"]
    assert main([*args, "doctor"]) == 0
    operations = json.loads(capsys.readouterr().out)["operations"]
    assert "recovery" not in operations["dispatch-context"]
    gated = operations["verification run"]
    assert gated["reason"] == "VERIFICATION_NOT_ENABLED"
    assert gated["recovery"]["requires_human"]
    workspace.create_task("A", "impl", "A")
    assert main([*args, "task", "lint", "A"]) == 0
    findings = json.loads(capsys.readouterr().out)["findings"]
    assert findings and all(f["recovery"]["category"] != "unknown" for f in findings)
