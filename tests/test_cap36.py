import json

from test_actor_registration import _activated, _ready_task, _review_auth, _transition_auth
from test_dispatch_next_command import workspace as workspace
from test_review_runner_separation import _policy, _to_review
from test_verification_executor import ready

from esaa.cli import main


def probe(root, capsys, actor, *args, runner="codex"):
    before = {p: p.read_bytes() for p in (root / ".roadmap").rglob("*") if p.is_file()}
    assert main(["--root", str(root), "--runner", runner, "capabilities", "--actor", actor, *args]) == 0
    assert before == {p: p.read_bytes() for p in (root / ".roadmap").rglob("*") if p.is_file()}
    return json.loads(capsys.readouterr().out)


def test_actor_and_task(workspace, capsys):
    s = workspace
    s.create_task("A", "impl", "test")
    s.create_task("B", "impl", "B", depends_on=["A"])

    def query(*args):
        return probe(s.root, capsys, "agent-impl", *args)

    assert query()["authorization"] == "conditional"
    assert query("--task-id", "A")["can_execute"]
    assert query("--task-id", "B")["error_code"] == "DEPENDENCY_NOT_DONE"
    assert query("--task-id", "A", "--operation", "review")["error_code"] == "INVALID_TRANSITION"
    assert query("--task-id", "missing")["error_code"] == "TASK_NOT_FOUND"
    assert probe(s.root, capsys, "orchestrator")["authorization"] == "denied"
    s.claim_task("A", "agent-impl")
    assert "candidate" in query("--task-id", "A")["missing_inputs"]
    assert probe(s.root, capsys, "other", "--task-id", "A")["error_code"] == "LOCK_VIOLATION"


def test_signed_claim(tmp_path, repo_root, capsys):
    s, k = _activated(tmp_path, repo_root)
    actor = "agent-spec"
    args = ["--task-id", "T-1000"]
    assert probe(s.root, capsys, "unknown", *args)["error_code"] == "ACTOR_NOT_REGISTERED"
    assert probe(s.root, capsys, actor, *args)["authorization"] == "conditional"
    auth = _transition_auth(k["spec"], k["project_id"], "cc" * 16, actor, "T-1000", "claim")
    path = tmp_path / "auth.json"
    path.write_text(json.dumps(auth))
    args.extend(["--authorization", str(path)])
    for _ in range(2):
        result = probe(s.root, capsys, actor, *args)
        assert result["authorization"] == "allowed" and result["proof"] == "dry_run"
        assert auth["signature_hex"] not in json.dumps(result)
    path.write_text(json.dumps(dict(auth, signature_hex="00" * 64)))
    assert probe(s.root, capsys, actor, *args)["authorization"] == "denied"
    s.claim_task("T-1000", actor, authorization=auth)


def test_review_decision(tmp_path, repo_root, capsys):
    s, k = _activated(tmp_path, repo_root)
    _ready_task(s, keys=k)
    actor = "reviewer-qa"
    args = ["--task-id", "T-1000", "--operation", "review"]
    r = probe(tmp_path, capsys, actor, *args)
    assert not r["can_execute"] and "decision" in r["missing_inputs"]
    assert probe(tmp_path, capsys, "agent-spec", *args)["authorization"] == "denied"
    decision = "request_changes"
    auth = _review_auth(k["reviewer"], k["project_id"], "ef" * 16, actor, "T-1000", decision)
    path = tmp_path / "auth.json"
    path.write_text(json.dumps(auth))
    candidate = tmp_path / "review.json"
    candidate.write_text(
        json.dumps(
            dict(
                activity_event=dict(
                    task_id="T-1000",
                    action="review",
                    prior_status="review",
                    decision=decision,
                    tasks=["T-1000"],
                )
            )
        )
    )
    result = probe(
        tmp_path, capsys, actor, *args, "--candidate", str(candidate), "--authorization", str(path)
    )
    assert result["can_execute"] and decision not in json.dumps(result)
    s.review_task("T-1000", actor, decision, authorization=auth)


def test_runner_separation(contract_bundle, capsys, monkeypatch):
    _policy(contract_bundle, 'review_runner_separation: "enforce"\n')
    _to_review(contract_bundle, monkeypatch)

    def result(runner):
        return probe(contract_bundle, capsys, "agent-qa", "--task-id", "T-A", runner=runner)

    assert result("runner-a")["error_code"] == "SELF_REVIEW_FORBIDDEN"
    assert result("runner-b")["authorization"] == "conditional"


def test_operator(workspace, capsys):
    (workspace.root / ".roadmap/RUNTIME_POLICY.yaml").write_text('runner_validation: "strict"\n')
    assert probe(workspace.root, capsys, "agent-impl", runner="missing")["error_code"] == "RUNNER_UNKNOWN"
    r = probe(workspace.root, capsys, "agent-impl", "--operation", "task release", runner="missing")
    assert r["error_code"] == "OPERATOR_REQUIRED" and not r["operator_gate"]["passed"]


def test_verification_plan(contract_bundle, capsys, monkeypatch):
    s, candidate = ready(contract_bundle)
    monkeypatch.setattr("esaa.verification_executor.execute_check", lambda *_: 1 / 0)
    path = s.root / "input.json"
    path.write_text(json.dumps(candidate))
    r = probe(
        s.root,
        capsys,
        "agent-impl",
        "--task-id",
        "T-C",
        "--operation",
        "verification.run",
        "--candidate",
        str(path),
    )
    assert r["authorization"] == "allowed"
    assert "file_updates" not in json.dumps(r)


def test_alias_and_role(tmp_path, repo_root, capsys):
    from test_actor_registration import _alias_auth

    svc, k = _activated(tmp_path, repo_root)
    alias = "agent-secondary"
    auth = _alias_auth(k["owner"], k["project_id"], "d8" * 16, "agent-spec", alias)
    svc.bind_actor_alias(actor_id="agent-spec", alias_id=alias, authorization=auth)
    r = probe(tmp_path, capsys, alias, "--operation", "review")
    assert r["canonical_actor"] == "agent-spec" and r["registered_scope"] == ["claim"]
    assert r["authorization"] == "denied" and not r["review_role_gate"]["passed"]
    assert k["spec_pub"] not in json.dumps(r)
    claim = _transition_auth(k["spec"], k["project_id"], "d9" * 16, alias, "T-1000", "claim")
    path = tmp_path / "alias.json"
    path.write_text(json.dumps(claim))
    assert probe(tmp_path, capsys, alias, "--task-id", "T-1000", "--authorization", str(path))["can_execute"]


def test_changed_revision(workspace, capsys, monkeypatch):
    workspace.create_task("A", "impl", "A")
    monkeypatch.setattr("esaa.capabilities.contract_digest", lambda root: "changed")
    r = probe(workspace.root, capsys, "agent-impl", "--task-id", "A")
    assert not r["can_execute"] and r["error_code"] == "STALE_STATE_HASH"
    assert "context_token" not in r


def test_issue_and_terminal(workspace, capsys):
    s = workspace
    s.create_task("A", "impl", "A")
    s.claim_task("A", "agent-impl")
    s.complete_task("A", "agent-impl", ["unit"])
    s.review_task("A", "agent-qa", "approve")
    args = ["--task-id", "A"]
    assert probe(s.root, capsys, "agent-impl", *args)["authorization"] == "not_applicable"
    report = dict(
        activity_event=dict(
            task_id="A",
            prior_status="done",
            action="issue.report",
            issue_id="ISS-1",
            title="test",
            severity="low",
            evidence=dict(symptom="missing", repro_steps=["step"]),
        )
    )
    path = s.root / "issue.json"
    path.write_text(json.dumps(report))
    r = probe(s.root, capsys, "agent-impl", *args, "--candidate", str(path))
    assert r["operation"] == "issue.report" and r["can_execute"]
    assert s.submit(report, "agent-impl", dry_run=True)["status"] == "dry_run"
