import pytest
from test_dispatch_next_command import workspace as workspace

from esaa.errors import ESAAError
from esaa.runtime_policy import validate_policy
from esaa.task_readiness import assess

STRICT = {"task_readiness": "strict"}


def test_gaps():
    task = dict(
        title="A",
        task_kind="impl",
        description="Conforme combinado",
        acceptance_criteria=["OK", "retorna 200", "Retorna 200!"],
    )
    r = assess(task, STRICT)
    assert r["blocked"]
    assert {x["code"] for x in r["findings"]} == {
        "EXTERNAL_CONTEXT",
        "VAGUE_CRITERION",
        "DUPLICATE_CRITERION",
        "NO_OUTPUT",
    }
    assert not assess(task, {})["blocked"]
    assert not assess(dict(title="A", description="as discussed", task_kind="qa"), {})["sufficient"]
    with pytest.raises(ESAAError, match="task_readiness"):
        validate_policy({"task_readiness": "maybe"})


def test_inline():
    task = dict(title="Check", task_kind="qa", description="Testar API. Aceite: GET /health retorna 200")
    assert assess(task, STRICT)["sufficient"]
    task["description"] = "Aceite: OK"
    assert not assess(task, STRICT)["sufficient"]


def test_strict(workspace):
    workspace.create_task("A", "impl", "Title")
    assert workspace.eligible()["eligible_count"] == 1
    assert not workspace.dispatch_context("A")["task_readiness"]["sufficient"]
    (workspace.root / ".roadmap/RUNTIME_POLICY.yaml").write_text("task_readiness: strict\n")
    log = workspace.root / ".roadmap/activity.jsonl"
    before = log.read_bytes()
    assert workspace.eligible()["insufficient_tasks"] == ["A"]
    ctx = workspace.dispatch_context("A", actor="agent-impl")
    assert ctx["admission"]["status"] == "blocked" and ctx["next_operation"] == "task lint"
    assert not ctx["next_command_argv"]
    with pytest.raises(ESAAError) as err:
        workspace.claim_task("A", actor="agent-impl")
    assert err.value.code == "TASK_NOT_SELF_CONTAINED" and not err.value.penalizes_counter
    assert before == log.read_bytes()


@pytest.mark.parametrize("parallel", [1, 2])
def test_run_keeps_blocked_dependencies(workspace, parallel):
    workspace.create_task("A", "impl", "Title")
    workspace.create_task(
        "B", "qa", "Verify", depends_on=["A"], description="Consultar API. Aceite: GET retorna 200"
    )
    (workspace.root / ".roadmap/RUNTIME_POLICY.yaml").write_text("task_readiness: strict\n")
    assert workspace.run(dry_run=True, parallel=parallel)["would_append_events"] == 0
