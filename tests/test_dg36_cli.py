import pytest
from test_agent_05 import query
from test_dispatch_next_command import workspace as workspace
from test_verification_executor import ready

from esaa.errors import ESAAError


def test_claim_prediction(workspace, capsys):
    root = workspace.root
    for name, deps in [("A", []), ("B", ["A"])]:
        workspace.create_task(name, task_kind="impl", title=name, depends_on=deps)

    def snapshot():
        return {p: p.read_bytes() for p in root.rglob("*") if p.is_file()}

    before = snapshot()
    result = query(root, capsys, "--recovery", "doctor", "--actor", "agent-impl", "--task-id", "B")
    assert before == snapshot()
    with pytest.raises(ESAAError) as caught:
        workspace.claim_task("B", actor="agent-impl")
    assert caught.value.code == result["operations"]["submit"]["reason"] == "DEPENDENCY_NOT_DONE"
    assert result["operations"]["submit"]["recovery"]["step"] == "wait_for_dependencies_done"
    assert (
        query(root, capsys, "doctor", "--task-id", "unknown")["operations"]["submit"]["reason"]
        == "TASK_NOT_FOUND"
    )


def test_wrong_owner(contract_bundle, capsys):
    svc, candidate = ready(contract_bundle)
    result = query(contract_bundle, capsys, "doctor", "--actor", "agent-qa", "--task-id", "T-C")
    with pytest.raises(ESAAError) as caught:
        svc.verification_run("T-C", candidate, "agent-qa", dry_run=True)
    assert caught.value.code == result["operations"]["verification run"]["reason"] == "LOCK_VIOLATION"


def test_strict(workspace, capsys):
    (workspace.root / ".roadmap/RUNTIME_POLICY.yaml").write_text("runner_validation: strict\n")
    result = query(workspace.root, capsys, "--runner", "unknown-runner", "doctor")
    assert result["operations"]["submit"]["reason"] == "RUNNER_UNKNOWN"
    assert not result["operations"]["dispatch-context"]["blocked"]
