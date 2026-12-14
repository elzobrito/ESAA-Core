import json

import pytest
from test_agent_05 import query
from test_contract_migrate import _install_legacy, _workspace

from esaa.contract_migrate import migrate_active_contracts
from esaa.errors import ESAAError


def test_legacy_lifecycle(tmp_path, capsys):
    s = _workspace(tmp_path)
    _install_legacy(tmp_path)
    path = tmp_path / ".roadmap/roadmap.schema.json"
    doc = json.loads(path.read_bytes())
    doc["$defs"]["task"]["properties"]["extra"] = {"type": "boolean"}
    path.write_text(json.dumps(doc))
    migrate_active_contracts(tmp_path)
    assert json.loads(path.read_bytes())["$defs"]["task"]["properties"]["extra"] == {"type": "boolean"}
    assert migrate_active_contracts(tmp_path)["status"] == "unchanged"
    s.create_task(
        "A",
        "impl",
        "API",
        task_type="feature",
        acceptance_criteria=["200"],
        required_review_mode="functional",
        request_id="create",
    )
    query(tmp_path, capsys, "task", "amend", "A", "--acceptance-criterion", "201", "--request-id", "amend")
    s.claim_task("A", "agent-impl", request_id="claim")
    s.complete_task("A", "agent-impl", ["unit"], request_id="complete")
    s.review_task("A", "agent-qa", "approve", review_mode="functional", request_id="review")
    assert s.task_state("A")["task"]["status"] == "done"


def test_conflict_before_either_write(tmp_path):
    _workspace(tmp_path)
    _install_legacy(tmp_path)
    folder = tmp_path / ".roadmap"
    path = folder / "roadmap.schema.json"
    doc = json.loads(path.read_bytes())
    doc["$defs"]["task"]["properties"]["task_type"] = {"type": "number"}
    path.write_text(json.dumps(doc))
    before = {p: p.read_bytes() for p in folder.rglob("*") if p.is_file()}
    with pytest.raises(ESAAError) as e:
        migrate_active_contracts(tmp_path)
    assert e.value.code == "CONTRACT_MIGRATE_CONFLICT"
    assert before == {p: p.read_bytes() for p in folder.rglob("*") if p.is_file()}
