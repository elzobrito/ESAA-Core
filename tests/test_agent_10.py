from test_agent_05 import query
from test_dispatch_next_command import workspace as workspace
from test_verification_executor import ready
from test_verification_gate import attest

from esaa.bootstrap import bootstrap_workspace
from esaa.queries import resume


def test_resume(workspace, capsys):
    def rows():
        return query(workspace.root, capsys, "resume", "--actor", "agent-impl")["tasks"]

    assert rows() == []
    for i in "AB":
        workspace.create_task(i, "impl", i)
        workspace.claim_task(i, "agent-impl")
    assert len(rows()) == 2
    workspace.complete_task("A", "agent-impl", ["test"])
    assert rows()[0]["next_operation"] == "await_review"
    workspace.review_task("A", "agent-qa", "approve")
    assert [t["task_id"] for t in rows()] == ["B"]


def test_runs(tmp_path, monkeypatch):
    root = tmp_path / "project"
    bootstrap_workspace(root)
    svc, candidate = ready(root)
    attest(svc, candidate, monkeypatch)
    log = root / ".roadmap/activity.jsonl"
    before = log.read_bytes()
    assert resume(root, "agent-impl")["tasks"][0]["recorded_runs"]
    assert resume(root, "agent-impl", "T-C", candidate)["tasks"][0]["candidate_verified"]
    assert before == log.read_bytes()
