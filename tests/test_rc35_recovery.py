import json

import pytest

from esaa.cli import main
from esaa.errors import ESAAError, recovery_hint
from esaa.recovery import annotate_result, catalogue, verification_error
from esaa.reject_codes import ALL_CODES


def test_inventory_and_no_blind_writes(tmp_path, capsys):
    root = tmp_path / "absent"
    assert main(["--root", str(root), "recovery"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert not root.exists()
    assert data == catalogue()
    rules = data["rules"]
    assert set(rules) == set(ALL_CODES) | set(data["supplemental"])
    assert {"ATTEMPT_TIMEOUT", "LLM_PARSE_FAILED", "WRITE_PERMISSION", "CONTEXT_UNAVAILABLE"} <= set(
        data["supplemental"]
    )
    assert len({v["step"] for v in rules.values()}) == len(rules)
    for key, rule in rules.items():
        assert rule == recovery_hint(key)
        assert rule["category"] != "unknown" and rule["operation"]
        assert not rule["retryable"] and rule["max_retries"] == 0
        assert rule["commit_state"] == "unknown" and rule["reconcile_before_resubmit"]
        if rule["category"] in ("integrity", "authorization"):
            assert rule["requires_human"]
    assert {code for code in rules if recovery_hint(code, read_only=True)["retryable"]} == {
        "STORE_LOCK_TIMEOUT"
    }


def test_external_and_parsing(capsys):
    assert main(["recovery", "NEW_EXTERNAL_CODE"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert not data["known"]
    assert data["recovery"]["strategy"] == "halt" and data["recovery"]["requires_human"]
    assert main(["--recovery", "task", "create", "A", "--kind", "SECRET"]) == 2
    err = capsys.readouterr().err
    assert "SECRET" not in err
    assert json.loads(err)["error_code"] == "INVALID_ARGUMENT"
    with pytest.raises(SystemExit) as exc:
        main(["bad-command"])
    assert exc.value.code == 2


@pytest.mark.parametrize("args,retry", [(["eligible"], True), (["init"], False), (["verify"], False)])
def test_lock_budget(args, retry, capsys, monkeypatch):
    calls = []

    def fail(ctx):
        calls.append(ctx)
        raise ESAAError("STORE_LOCK_TIMEOUT", "busy")

    monkeypatch.setattr("esaa.cli.dispatch_cli", fail)
    assert main(["--recovery", *args]) == 1
    advice = json.loads(capsys.readouterr().err)["recovery"]
    assert len(calls) == 1
    assert advice["retryable"] is retry
    assert advice["max_retries"] == int(retry)
    assert advice["retry_after_ms"] == (1000 if retry else None)


def test_committed_context_and_results():
    result = {"committed": True, "context_error": "CONTEXT_UNAVAILABLE"}
    annotate_result("claim", result)
    advice = result["context_recovery"]
    assert advice["commit_state"] == "committed" and not advice["retryable"]
    assert advice["operation"] == "dispatch-context"
    assert verification_error({"status": "stale"}) == "VERIFICATION_STALE"
    assert (
        verification_error({"status": "failed", "results": [{"status": "unavailable"}]})
        == "VERIFICATION_UNAVAILABLE"
    )
    assert verification_error({"status": "passed"}) is None
    batch = {"results": [{"status": "rejected"}, {"status": "accepted"}]}
    annotate_result("process", batch)
    assert batch["results"][0]["recovery"]["category"] == "input"
    assert "recovery" not in batch["results"][1]


def test_historical_rejections_leave_original_events_intact():
    events = [{"action": "output.rejected", "event_seq": 8, "payload": {"error_code": "LLM_PARSE_FAILED"}}]
    original = json.dumps(events)
    result = {"events": events}
    annotate_result("activity list", result)
    assert result["recovery_by_event_seq"]["8"]["step"] == "validate_agent_json_envelope"
    assert json.dumps(events) == original
