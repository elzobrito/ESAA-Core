import json

from test_contract_migrate import _install_legacy, _workspace

from esaa.contract_diff import TASK_FIELDS, compare, diagnose_contracts, load_contracts


def test_three_shapes(tmp_path):
    _workspace(tmp_path)
    clean = load_contracts(tmp_path)
    assert not compare(clean)[0]["migration_required"]
    _install_legacy(tmp_path)
    old = load_contracts(tmp_path)
    before = json.dumps(old)
    assert set(compare(old)[0]["fields"]["missing"]) == set(TASK_FIELDS) | {"review_mode", "binary"}
    assert json.dumps(old) == before
    task = old["roadmap.schema.json"]
    task["properties"]["tasks"]["items"] = task.pop("$defs")["task"]
    props = task["properties"]["tasks"]["items"]["properties"]
    props["task_type"] = {"type": "number"}
    props["local"] = {"type": "string"}
    report = compare(old)[0]
    assert "local" in report["fields"]["customized"]
    assert "task_type" in report["fields"]["incompatible"]
    assert not report["safe_to_apply"]
    (tmp_path / ".roadmap/roadmap.schema.json").write_text("{")
    assert diagnose_contracts(tmp_path)["error_code"] == "CONTRACT_MIGRATE_INVALID"
