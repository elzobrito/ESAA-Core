"""FIX-1807-QA — Independent QA review role policy."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from esaa.errors import ESAAError
from esaa.runtime_policy import resolve_role, review_authorization_mode
from esaa.service import ESAAService


def test_resolve_role_heuristic_qa() -> None:
    assert resolve_role("agent-qa") == "qa"
    assert resolve_role("agent-qa-v2") == "qa"


def test_resolve_role_heuristic_orchestrator() -> None:
    assert resolve_role("orchestrator") == "orchestrator"
    assert resolve_role("agent-orchestrator") == "orchestrator"


def test_resolve_role_default_agent() -> None:
    assert resolve_role("agent-spec") == "agent"
    assert resolve_role("agent-impl") == "agent"


def test_resolve_role_from_swarm_yaml(tmp_path: Path) -> None:
    (tmp_path / ".roadmap").mkdir()
    (tmp_path / ".roadmap" / "agents_swarm.yaml").write_text(
        yaml.safe_dump({"agents": {"alice": {"role": "qa"}}}),
        encoding="utf-8",
    )
    assert resolve_role("alice", root=tmp_path) == "qa"
    assert resolve_role("bob", root=tmp_path) == "agent"  # fallback heurístico


def test_review_authorization_mode_default_owner() -> None:
    assert review_authorization_mode({}) == "owner"
    assert review_authorization_mode({"review_authorization": "owner"}) == "owner"


def test_review_authorization_mode_qa_role() -> None:
    assert review_authorization_mode({"review_authorization": "qa_role"}) == "qa_role"


def test_review_authorization_mode_invalid_fails_closed() -> None:
    # AUD-O1-080: valor desconhecido nao cai mais silenciosamente em "owner".
    with pytest.raises(ESAAError) as exc:
        review_authorization_mode({"review_authorization": "weird"})
    assert exc.value.code == "POLICY_INVALID"


def _setup_qa_role_policy(contract_bundle: Path) -> None:
    rp = contract_bundle / ".roadmap" / "RUNTIME_POLICY.yaml"
    data = yaml.safe_load(rp.read_text(encoding="utf-8")) if rp.exists() else {}
    data["review_authorization"] = "qa_role"
    rp.write_text(yaml.safe_dump(data), encoding="utf-8")


def test_owner_review_rejected_when_qa_role(contract_bundle: Path) -> None:
    """Sob qa_role: owner (agent-spec) tenta review -> REVIEW_ROLE_VIOLATION."""
    svc = ESAAService(contract_bundle)
    svc.init(force=True, with_demo_tasks=True)
    _setup_qa_role_policy(contract_bundle)
    # Invalida cache de policy
    svc._policy_cache = None

    svc.submit(
        {"activity_event": {"action": "claim", "task_id": "T-1000", "prior_status": "todo"}},
        actor="agent-spec",
    )
    svc.submit(
        {
            "activity_event": {
                "action": "complete",
                "task_id": "T-1000",
                "prior_status": "in_progress",
                "verification": {"checks": ["ok"]},
            },
            "file_updates": [{"path": "docs/spec/T-1000.md", "content": "#\n"}],
        },
        actor="agent-spec",
    )

    with pytest.raises(ESAAError) as exc:
        svc.submit(
            {
                "activity_event": {
                    "action": "review",
                    "task_id": "T-1000",
                    "prior_status": "review",
                    "decision": "approve",
                    "tasks": ["T-1000"],
                }
            },
            actor="agent-spec",
        )
    assert exc.value.code == "REVIEW_ROLE_VIOLATION"


def test_qa_actor_can_review_when_qa_role(contract_bundle: Path) -> None:
    """Sob qa_role: agent-qa pode reviewar mesmo nao tendo feito claim."""
    svc = ESAAService(contract_bundle)
    svc.init(force=True, with_demo_tasks=True)
    _setup_qa_role_policy(contract_bundle)
    svc._policy_cache = None

    svc.submit(
        {"activity_event": {"action": "claim", "task_id": "T-1000", "prior_status": "todo"}},
        actor="agent-spec",
    )
    svc.submit(
        {
            "activity_event": {
                "action": "complete",
                "task_id": "T-1000",
                "prior_status": "in_progress",
                "verification": {"checks": ["ok"]},
            },
            "file_updates": [{"path": "docs/spec/T-1000.md", "content": "#\n"}],
        },
        actor="agent-spec",
    )

    # agent-qa faz review (nao foi o owner)
    r = svc.submit(
        {
            "activity_event": {
                "action": "review",
                "task_id": "T-1000",
                "prior_status": "review",
                "decision": "approve",
                "tasks": ["T-1000"],
            }
        },
        actor="agent-qa",
    )
    assert r["status"] == "accepted"


def test_default_owner_mode_backward_compat(contract_bundle: Path) -> None:
    """Sem policy explicita: owner pode reviewar (legado)."""
    svc = ESAAService(contract_bundle)
    svc.init(force=True, with_demo_tasks=True)

    svc.submit(
        {"activity_event": {"action": "claim", "task_id": "T-1000", "prior_status": "todo"}},
        actor="agent-spec",
    )
    svc.submit(
        {
            "activity_event": {
                "action": "complete",
                "task_id": "T-1000",
                "prior_status": "in_progress",
                "verification": {"checks": ["ok"]},
            },
            "file_updates": [{"path": "docs/spec/T-1000.md", "content": "#\n"}],
        },
        actor="agent-spec",
    )
    r = svc.submit(
        {
            "activity_event": {
                "action": "review",
                "task_id": "T-1000",
                "prior_status": "review",
                "decision": "approve",
                "tasks": ["T-1000"],
            }
        },
        actor="agent-spec",
    )
    assert r["status"] == "accepted"


def _qa_self_ws(tmp_path: Path, qa_self_review: str | None) -> ESAAService:
    from esaa.bootstrap import bootstrap_workspace

    bootstrap_workspace(tmp_path, profile="public")
    rp = tmp_path / ".roadmap" / "RUNTIME_POLICY.yaml"
    pol = yaml.safe_load(rp.read_text(encoding="utf-8"))
    pol["review_authorization"] = "qa_role"
    if qa_self_review is None:
        pol.pop("qa_self_review", None)
    else:
        pol["qa_self_review"] = qa_self_review
    rp.write_text(yaml.safe_dump(pol, sort_keys=False), encoding="utf-8")
    svc = ESAAService(tmp_path)
    svc.init()
    return svc


def test_qa_self_review_forbid_blocks_and_suggests_reviewers(tmp_path: Path) -> None:
    svc = _qa_self_ws(tmp_path, "forbid")
    svc.create_task("Q-1", "qa", "QA task", description="Write test. Aceite: ok.", outputs=["tests/test_q1.py"])
    svc.claim_task("Q-1", actor="agent-qa")
    svc.submit(
        {
            "activity_event": {
                "action": "complete",
                "task_id": "Q-1",
                "prior_status": "in_progress",
                "verification": {"checks": ["ok"]},
            },
            "file_updates": [{"path": "tests/test_q1.py", "content": "def test_x(): assert True\n"}],
        },
        actor="agent-qa",
    )
    with pytest.raises(ESAAError) as exc:
        svc.review_task("Q-1", actor="agent-qa", decision="approve")
    assert exc.value.code == "SELF_REVIEW_FORBIDDEN"
    assert "agent-qa-review" in exc.value.message

    res = svc.review_task("Q-1", actor="agent-qa-review", decision="approve")
    assert res["status"] == "accepted"


def test_qa_self_review_warn_and_default_mark_event(tmp_path: Path) -> None:
    from esaa.queries import review_context
    from esaa.store_runtime import parse_event_store

    for mode in ("warn", None):
        ws = tmp_path / (mode or "default")
        svc = _qa_self_ws(ws, mode)
        svc.create_task("Q-1", "qa", "QA task", description="Write test. Aceite: ok.", outputs=["tests/test_q1.py"])
        svc.claim_task("Q-1", actor="agent-qa")
        svc.submit(
            {
                "activity_event": {
                    "action": "complete",
                    "task_id": "Q-1",
                    "prior_status": "in_progress",
                    "verification": {"checks": ["ok"]},
                },
                "file_updates": [{"path": "tests/test_q1.py", "content": "def test_x(): assert True\n"}],
            },
            actor="agent-qa",
        )
        rc = review_context(ws, "Q-1", "agent-qa")
        assert rc["self_review"] is True
        res = svc.review_task("Q-1", actor="agent-qa", decision="approve")
        assert res["status"] == "accepted"
        events = parse_event_store(ws)
        rev = next(e for e in reversed(events) if e["action"] == "review")
        assert rev["payload"].get("_self_review") is True
        rp = ws / ".roadmap" / "RUNTIME_POLICY.yaml"
        pol = yaml.safe_load(rp.read_text(encoding="utf-8"))
        pol["qa_self_review"] = "forbid"
        rp.write_text(yaml.safe_dump(pol, sort_keys=False), encoding="utf-8")
        assert svc.verify_full()["verify_status"] == "ok"


def test_bootstrap_registers_agent_qa_review_and_forbids_self_review(tmp_path: Path) -> None:
    from esaa.bootstrap import bootstrap_workspace

    bootstrap_workspace(tmp_path, profile="public")
    swarm = yaml.safe_load((tmp_path / ".roadmap" / "agents_swarm.yaml").read_text(encoding="utf-8"))
    assert swarm["agents"]["agent-qa-review"]["role"] == "qa"
    pol = yaml.safe_load((tmp_path / ".roadmap" / "RUNTIME_POLICY.yaml").read_text(encoding="utf-8"))
    assert pol["qa_self_review"] == "forbid"
