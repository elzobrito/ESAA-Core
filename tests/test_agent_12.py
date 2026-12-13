import pytest
from test_agent_05 import query
from test_dispatch_next_command import workspace as workspace
from test_verification_executor import ready
from test_verification_gate import attest

from esaa.bootstrap import bootstrap_workspace
from esaa.errors import ESAAError
from esaa.queries import review_context


def test_review(workspace, capsys):
    s = workspace
    s.create_task("A", "impl", "Task", outputs=["src/a", "src/b"], acceptance_criteria=["criterion"])
    s.claim_task("A", "agent-impl")
    s.complete_task("A", "agent-impl", ["test"], file_updates=[dict(path="src/a", content="x")])
    with pytest.raises(ESAAError):
        review_context(s.root, "A", "agent-impl")
    ctx = query(s.root, capsys, "review-context", "A", "--actor", "agent-qa")
    assert ctx["missing_outputs"] == ["src/b"] and ctx["observed"][0]["artifact_verified"]
    assert ctx["criteria"][0]["gap"] and ctx["executed"] is None and "decision" not in ctx


def test_evidence(tmp_path, monkeypatch):
    root = tmp_path / "project"
    bootstrap_workspace(root)
    s, c = ready(root)
    attest(s, c, monkeypatch)
    s.submit(c, actor="agent-impl")
    assert review_context(root, "T-C", "agent-qa")["executed"]["status"] == "passed_at_completion"

    def stale(*args):
        raise ESAAError("VERIFICATION_FAILED", "missing log")

    monkeypatch.setattr("esaa.verification_results.find_result", stale)
    assert review_context(root, "T-C", "agent-qa")["executed"]["error"] == "VERIFICATION_FAILED"
