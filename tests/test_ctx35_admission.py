import json

import pytest
from test_actor_registration import _activated, _ready_task, _review_auth, _transition_auth
from test_dispatch_next_command import workspace as workspace
from test_review_runner_separation import _policy, _to_review
from test_verification_executor import ready
from test_verification_gate import attest

from esaa.bootstrap import bootstrap_workspace
from esaa.errors import ESAAError


def codes(ctx):
    return {r["code"] for r in ctx["admission"]["requirements"] if r["code"]}


def test_signed(tmp_path, repo_root):
    svc, keys = _activated(tmp_path, repo_root)
    tid = "T-1000"
    actor = "agent-spec"

    def context(**kw):
        return svc.dispatch_context(tid, actor=actor, **kw)

    assert context()["admission"]["signature_required"]
    assert "ACTOR_AUTH_FAILED" in codes(context())
    assert not context()["next_command"]
    auth = _transition_auth(keys["spec"], keys["project_id"], "11" * 16, actor, tid, "claim")
    log = tmp_path / ".roadmap/activity.jsonl"
    before = log.read_bytes()
    for _ in range(2):
        c = context(authorization=auth)
        assert c["ready_to_submit"] and auth["signature_hex"] not in json.dumps(c)
    assert log.read_bytes() == before
    svc.claim_task(tid, actor, authorization=auth)
    assert not context()["ready_to_submit"]


def test_signed_review(tmp_path, repo_root):
    s, k = _activated(tmp_path, repo_root)
    _ready_task(s, keys=k)
    t = "T-1000"
    assert not s.dispatch_context(t, actor="agent-spec")["ready_to_submit"]
    actor = "reviewer-qa"
    c = s.dispatch_context(t, actor=actor)
    assert not c["next_command"] and c["review_evidence"]["observed"]
    auth = _review_auth(k["reviewer"], k["project_id"], "cf" * 16, actor, t, "request_changes")
    payload = dict(
        activity_event=dict(
            action="review", task_id=t, tasks=[t], prior_status="review", decision="request_changes"
        )
    )
    c = s.dispatch_context(t, actor=actor, candidate=payload, authorization=auth)
    assert c["ready_to_submit"] and "--decision" not in c["next_command_argv"]
    assert s.task_state(t)["task"]["status"] == "review"


def test_runner(workspace, monkeypatch):
    s = workspace
    s.create_task("A", "impl", "A")
    (s.root / ".roadmap/RUNTIME_POLICY.yaml").write_text('runner_validation: "strict"\n')
    monkeypatch.setenv("ESAA_RUNNER_ID", "not-registered")
    c = s.dispatch_context("A")
    assert "RUNNER_UNKNOWN" in codes(c) and not c["next_command"]


def test_owner_and_scope(workspace):
    s = workspace
    s.create_task("A", "impl", "A", resource_limits={"max_file_updates": 1}, acceptance_criteria=["criteria"])
    s.claim_task("A", "owner")
    ctx = s.dispatch_context("A", actor="other")
    assert ctx["admission"]["status"] == "blocked" and "LOCK_VIOLATION" in codes(ctx)
    assert ctx["task"]["assigned_to"] == "owner" and ctx["effective_limits"]["max_file_updates"] == 1
    assert ctx["boundaries"]["forbidden_write"] and ctx["task"]["acceptance_criteria"]
    assert "candidate" in ctx["missing_inputs"]
    example = ctx["example_envelope"]
    with pytest.raises(ESAAError, match="sample checks"):
        s.submit(example, "owner", dry_run=True)
    example["activity_event"]["verification"]["checks"] = ["pytest"]
    example["file_updates"] = [{"path": ".roadmap/x", "content": "x"}]
    assert "BOUNDARY_VIOLATION" in codes(s.dispatch_context("A", candidate=example))


def test_gate(tmp_path, monkeypatch):
    root = tmp_path / "project"
    bootstrap_workspace(root)
    s, c = ready(root)

    def view():
        return s.dispatch_context("T-C", candidate=c)

    assert "VERIFICATION_REQUIRED" in codes(view())
    attest(s, c, monkeypatch, False)
    assert "VERIFICATION_FAILED" in codes(view())
    attest(s, c, monkeypatch)
    assert view()["ready_to_submit"]
    c["file_updates"][0]["content"] = "changed"
    assert "VERIFICATION_STALE" in codes(view()) and not view()["next_command"]


def test_review_separation(contract_bundle, monkeypatch):
    _policy(contract_bundle, 'review_runner_separation: "enforce"\n')
    s = _to_review(contract_bundle, monkeypatch)
    assert "SELF_REVIEW_FORBIDDEN" in codes(s.dispatch_context("T-A", actor="agent-qa"))
    monkeypatch.setenv("ESAA_RUNNER_ID", "runner-b")
    c = s.dispatch_context("T-A", actor="agent-qa")
    assert "review_evidence" in c and c["decision_required"] and not c["next_command"]
    s.review_task("T-A", "agent-qa", "approve")
    d = s.dispatch_context("T-A")
    assert (
        d["admission"]["status"] == "terminal"
        and not d["next_command"]
        and d["allowed_actions"] == ["issue.report"]
    )


def test_invalid_policy_is_readable(workspace):
    workspace.create_task("A", "impl", "A")
    (workspace.root / ".roadmap/RUNTIME_POLICY.yaml").write_text("runner_validation: invalid\n")
    c = workspace.dispatch_context("A")
    assert c["task"]["status"] == "todo"
    assert "POLICY_INVALID" in codes(c)
    assert c["admission"]["status"] == "blocked" and not c["next_command_argv"]
