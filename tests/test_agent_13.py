"""Cross-feature regression on fresh and enrolled workspaces."""

import json

import pytest
from test_actor_registration import _activated, _ready_task, _review_auth
from test_agent_05 import query
from test_dispatch_next_command import workspace as workspace

from esaa.cli import main
from esaa.store_runtime import parse_event_store


def test_signed_review(tmp_path, repo_root, capsys):
    svc, keys = _activated(tmp_path, repo_root)
    root = svc.root
    _ready_task(svc, keys=keys)
    before = parse_event_store(root)
    assert query(root, capsys, "capabilities")["identity_mode"] == "signed"
    assert (
        query(root, capsys, "resume", "--actor", "agent-spec")["tasks"][0]["next_operation"] == "await_review"
    )
    ctx = query(root, capsys, "review-context", "T-1000", "--actor", "reviewer-qa")
    assert ctx["signature_required"] and not ctx["independence_proven"] and "decision" not in ctx
    assert main(["--root", str(root), "review-context", "T-1000", "--actor", "agent-spec"]) == 1
    assert before == parse_event_store(root)
    auth = _review_auth(keys["reviewer"], keys["project_id"], "ab" * 16, "reviewer-qa", "T-1000", "approve")
    svc.review_task("T-1000", "reviewer-qa", "approve", authorization=auth)
    assert svc.verify_full()["verify_status"] == "ok"


@pytest.mark.parametrize("inline", [False, True])
def test_cli_cycle(workspace, capsys, inline):
    s = workspace
    root = s.root
    s.create_task("T", "impl", "Example", outputs=["src/a"])
    responses = []

    def run(*args):
        r = query(root, capsys, *args)
        responses.append(r)
        return r

    for action, actor, opts in [
        ("claim", "agent-impl", []),
        ("complete", "agent-impl", ["--check", "unit"]),
        ("review", "agent-qa", ["--decision", "approve"]),
    ]:
        r = run(action, "T", "--actor", actor, *opts, *(["--include-context"] if inline else []))
        ctx = r["next_context"] if inline else run("dispatch-context", "T")
        assert ctx["last_event_seq"] == r["last_event_seq"]
        if action == "complete":
            assert ctx["decision_required"] and ctx["next_command"] is None
    assert s.task_state("T")["task"]["status"] == "done"
    assert s.verify_full()["projection_hash_sha256"] == r["projection_hash_sha256"]
    print(
        json.dumps(
            dict(
                inline=inline,
                calls=len(responses),
                estimated_tokens=(len(json.dumps(responses, ensure_ascii=False)) + 3) // 4,
            )
        )
    )
