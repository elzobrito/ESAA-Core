import pytest
from test_verification_executor import ready
from test_verification_gate import attest

from esaa.bootstrap import bootstrap_workspace
from esaa.errors import ESAAError


def test_real_gate(tmp_path, monkeypatch):
    root = tmp_path / "demo"
    bootstrap_workspace(root)
    svc, candidate = ready(root)
    ctx = svc.dispatch_context("T-C")
    assert ctx["next_operation"] == "prepare_candidate" and not ctx["ready_to_submit"]
    assert not ctx["next_command"] and "example_envelope" not in ctx
    assert ctx["verification_argv"] is None
    assert svc.dispatch_context("T-C", candidate=candidate)["next_operation"] == "verification.run"
    attest(svc, candidate, monkeypatch)
    svc.submit(candidate, actor="agent-impl", dry_run=True)
    candidate["file_updates"][0]["content"] = "different"
    with pytest.raises(ESAAError, match="another candidate"):
        svc.submit(candidate, actor="agent-impl", dry_run=True)
