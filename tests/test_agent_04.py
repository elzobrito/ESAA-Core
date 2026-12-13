import json

from test_actor_registration import _activated

from esaa.cli import main
from esaa.errors import recovery_hint


def test_blocked(tmp_path, repo_root, monkeypatch, capsys):
    svc, _ = _activated(tmp_path, repo_root)
    monkeypatch.delenv("ESAA_TRUST_ROOT")
    assert svc.verify()["verify_status"] == "blocked"
    assert main(["--root", str(svc.root), "verify"]) == 2
    assert json.loads(capsys.readouterr().out)["error_code"] == "BLOCKED_ENVIRONMENT"
    assert main(["--root", str(svc.root), "--recovery", "eligible"]) == 1
    assert json.loads(capsys.readouterr().err)["recovery"]["requires_human"]
    assert recovery_hint("PRIOR_STATUS_MISMATCH")["operation"] == "dispatch-context"
    assert recovery_hint("APPEND_VERIFY_FAILED")["commit_state"] == "unknown"
