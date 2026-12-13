from copy import deepcopy

import pytest
from test_dispatch_next_command import workspace as workspace
from test_task_release import setup_service
from test_verification_executor import ready
from test_verification_gate import attest

from esaa.errors import ESAAError
from esaa.queries import resume


def test_lost_run(contract_bundle, monkeypatch):
    svc, candidate = ready(contract_bundle)
    run = attest(svc, candidate, monkeypatch)
    del candidate["activity_event"]["verification"]["execution_id"]
    original = deepcopy(candidate)

    def query():
        return resume(contract_bundle, "agent-impl", "T-C", candidate)["tasks"][0]

    row = query()
    assert candidate == original
    assert row["candidate_verified"] and row["execution_id"] == run["run_id"]
    assert row["ready_to_submit"] and row["next_command_argv"]
    candidate["file_updates"][0]["content"] = "different"
    row = query()
    assert not row["candidate_verified"] and row["next_operation"] == "verification.run"
    assert not row["next_command_argv"]


def test_review_and_effects(workspace):
    s = workspace

    def row():
        return resume(s.root, "agent-impl", "A")["tasks"][0]

    s.create_task("A", "impl", "A", outputs=["src/a.txt"])
    assert row()["expected_action"] == "claim"
    s.claim_task("A", "agent-impl")
    assert not resume(s.root, "other", "A")["tasks"]
    cycle = row()["cycle_seq"]
    s.complete_task("A", "agent-impl", ["test"], file_updates=[dict(path="src/a.txt", content="ok")])
    assert row()["effects"][0]["state"] == "applied"
    path = s.root / "src/a.txt"
    path.unlink()
    assert row()["next_operation"] == "reconcile_effects" and not path.exists()
    path.write_text("ok")
    s.review_task("A", "agent-qa", "request_changes")
    changed = row()
    assert changed["cycle_seq"] > cycle and not changed["last_delivery"]["current_cycle"]
    assert changed["last_review"]["decision"] == "request_changes"
    assert changed["next_operation"] == "prepare_candidate"
    s.complete_task("A", "agent-impl", ["again"])
    s.review_task("A", "agent-qa", "approve")
    assert row()["status"] == "done" and row()["next_operation"] is None


def test_release(contract_bundle, repo_root, monkeypatch):
    s = setup_service(contract_bundle, repo_root, monkeypatch)
    s.claim_task("T-A", "agent-old")
    s.release_task("T-A", reason="paused")
    row = resume(contract_bundle, "agent-old", "T-A")["tasks"][0]
    assert row["release_reason"] == "paused" and row["next_command_argv"] is None
    s.claim_task("T-A", "agent-new")
    assert not resume(contract_bundle, "agent-old", "T-A")["tasks"]


def test_mixed_revision(workspace, monkeypatch):
    workspace.create_task("A", "impl", "A")
    workspace.claim_task("A", "agent-impl")
    original = type(workspace).dispatch_context

    def race(*args, **kwargs):
        result = original(*args, **kwargs)
        workspace.create_task("B", "impl", "B")
        return result

    monkeypatch.setattr(type(workspace), "dispatch_context", race)
    with pytest.raises(ESAAError) as caught:
        resume(workspace.root, "agent-impl")
    assert caught.value.code == "STALE_STATE_SEQ"


def test_reviewer_receipt_and_rejection(workspace):
    s = workspace
    s.create_task("A", "impl", "Claim")
    s.claim_task("A", "agent-impl")
    s.reject_output("A", error_code="INPUT_INVALID", source_action="complete", message="bad")
    row = resume(s.root, "agent-impl")["tasks"][0]
    assert row["last_rejection"]["recovery"]["strategy"] == "correct"
    s.complete_task("A", "agent-impl", ["test"])
    s.review_task("A", "agent-qa", "request_changes")
    receipt = resume(s.root, "agent-qa", "A")["tasks"][0]
    assert receipt["decision"] == "request_changes" and receipt["next_command_argv"] is None
    assert not resume(s.root, "other", "A")["tasks"]
