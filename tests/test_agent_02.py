import pytest
from test_dispatch_next_command import workspace as workspace

from esaa.errors import ESAAError


@pytest.mark.parametrize("decision", ["approve", "request_changes"])
def test_explicit(workspace, decision):
    s = workspace
    s.create_task("T", "impl", "Review")
    s.claim_task("T", "agent-impl")
    s.complete_task("T", "agent-impl", ["tested"])
    ctx = s.dispatch_context("T")
    assert decision in ctx["allowed_decisions"]
    assert "example_envelope" not in ctx and ctx["next_command_argv"] is None
    with pytest.raises(ESAAError):
        s.review_task("T", "agent-impl", decision)
    s.review_task("T", "agent-qa", decision)
