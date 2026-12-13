import pytest

from esaa.claim_admission import assert_claim_admissible
from esaa.dispatch import build_minimal_context
from esaa.errors import ESAAError
from esaa.seeds import list_eligible_tasks
from esaa.store import load_agent_contract, load_agent_result_schema


@pytest.mark.parametrize("replaced", [True, False])
def test_absent_dependency(contract_bundle, replaced):
    task = dict(
        task_id="B",
        status="todo",
        task_kind="impl",
        depends_on=["absent"],
        superseded_by=["C"] if replaced else [],
    )
    ctx = build_minimal_context(
        {"meta": {}, "tasks": [task]},
        task,
        load_agent_contract(contract_bundle),
        load_agent_result_schema(contract_bundle),
        root=contract_bundle,
    )
    assert not list_eligible_tasks([task])
    with pytest.raises(ESAAError) as exc:
        assert_claim_admissible([task], task)
    assert ctx["admission"]["requirements"][0]["code"] == exc.value.code
    assert ctx["admission"]["requirements"][-1]["observed"] == "unknown"
    assert not ctx["next_command"]
