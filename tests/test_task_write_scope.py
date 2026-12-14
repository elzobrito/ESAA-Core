"""Tests for per-task write scope enforcement (TASK_SCOPE_VIOLATION / task_write_scope)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml

from esaa.bootstrap import bootstrap_workspace
from esaa.boundary_paths import is_path_like_scope
from esaa.errors import ESAAError
from esaa.queries import review_context
from esaa.recovery import catalogue
from esaa.service import ESAAService
from esaa.store_runtime import parse_event_store


def _make_ws(tmp_path: Path, mode: str | None = "enforce") -> ESAAService:
    bootstrap_workspace(tmp_path, profile="public")
    svc = ESAAService(tmp_path)
    svc.init()
    pol_path = tmp_path / ".roadmap" / "RUNTIME_POLICY.yaml"
    pol = yaml.safe_load(pol_path.read_text(encoding="utf-8"))
    if mode is None:
        pol.pop("task_write_scope", None)
    else:
        pol["task_write_scope"] = mode
    pol_path.write_text(yaml.safe_dump(pol, sort_keys=False), encoding="utf-8")
    return svc


def _complete_env(task_id: str, files: list[dict[str, str]]) -> dict[str, Any]:
    return {
        "activity_event": {
            "action": "complete",
            "task_id": task_id,
            "prior_status": "in_progress",
            "notes": "done",
            "verification": {"checks": ["checked"]},
        },
        "file_updates": files,
    }


def test_01_enforce_rejects_out_of_scope_write(tmp_path: Path) -> None:
    svc = _make_ws(tmp_path, mode="enforce")
    svc.create_task("T-A1", "impl", "Scoped", description="Write a.py. Aceite: ok.", outputs=["src/a.py"])
    svc.claim_task("T-A1", actor="agent-impl")
    with pytest.raises(ESAAError) as exc:
        svc.submit(_complete_env("T-A1", [{"path": "src/hack.py", "content": "x=1\n"}]), actor="agent-impl")
    assert exc.value.code == "TASK_SCOPE_VIOLATION"
    assert not (tmp_path / "src/hack.py").exists()
    assert svc.task_state("T-A1")["task"]["status"] == "in_progress"


def test_02_within_scope_outputs_targets_and_dot_slash(tmp_path: Path) -> None:
    svc = _make_ws(tmp_path, mode="enforce")
    svc.create_task(
        "T-OK",
        "impl",
        "In scope",
        description="Write files. Aceite: ok.",
        outputs=["src/a.py"],
        targets=["src/b.py"],
    )
    svc.claim_task("T-OK", actor="agent-impl")
    res = svc.submit(
        _complete_env(
            "T-OK",
            [
                {"path": "./src/a.py", "content": "a = 1\n"},
                {"path": "src/b.py", "content": "b = 2\n"},
            ],
        ),
        actor="agent-impl",
    )
    assert res["status"] == "accepted"
    assert (tmp_path / "src/a.py").exists()
    assert (tmp_path / "src/b.py").exists()


def test_03_directory_prefix_with_and_without_slash(tmp_path: Path) -> None:
    svc = _make_ws(tmp_path, mode="enforce")
    svc.create_task(
        "T-DIR1", "impl", "Dir no slash", description="Dir. Aceite: ok.", targets=["src/mod"]
    )
    svc.claim_task("T-DIR1", actor="agent-impl")
    res = svc.submit(
        _complete_env("T-DIR1", [{"path": "src/mod/x.py", "content": "x=1\n"}]), actor="agent-impl"
    )
    assert res["status"] == "accepted"

    svc.create_task(
        "T-DIR2", "impl", "Dir with slash", description="Dir. Aceite: ok.", targets=["src/mod/"]
    )
    svc.claim_task("T-DIR2", actor="agent-impl")
    with pytest.raises(ESAAError) as exc:
        svc.submit(
            _complete_env("T-DIR2", [{"path": "src/other/x.py", "content": "x=1\n"}]), actor="agent-impl"
        )
    assert exc.value.code == "TASK_SCOPE_VIOLATION"


def test_04_non_path_targets_ignored(tmp_path: Path) -> None:
    assert not is_path_like_scope("documentation")
    assert not is_path_like_scope("Post PT/EN e imagem de capa")
    assert not is_path_like_scope("src/content/posts/pt/<slug-pt>.md")
    assert is_path_like_scope("src/a.py")
    assert is_path_like_scope("src/mod")
    assert is_path_like_scope("src/mod/")
    assert is_path_like_scope("src/**/*.py")

    svc = _make_ws(tmp_path, mode="enforce")
    svc.create_task(
        "T-FREE", "impl", "Free text target", description="Free. Aceite: ok.", targets=["documentation"]
    )
    svc.claim_task("T-FREE", actor="agent-impl")
    res = svc.submit(
        _complete_env("T-FREE", [{"path": "src/any.py", "content": "ok=1\n"}]), actor="agent-impl"
    )
    assert res["status"] == "accepted"


def test_05_empty_declared_scope_falls_back_to_role(tmp_path: Path) -> None:
    svc = _make_ws(tmp_path, mode="enforce")
    svc.create_task("T-EMPTY", "impl", "No outputs", description="No outputs. Aceite: ok.")
    svc.claim_task("T-EMPTY", actor="agent-impl")
    res = svc.submit(
        _complete_env("T-EMPTY", [{"path": "src/free.py", "content": "ok=1\n"}]), actor="agent-impl"
    )
    assert res["status"] == "accepted"


def test_06_off_and_advisory_record_scope_warnings(tmp_path: Path) -> None:
    svc_off = _make_ws(tmp_path / "off", mode="off")
    svc_off.create_task("T-OFF", "impl", "Off", description="Off. Aceite: ok.", outputs=["src/a.py"])
    svc_off.claim_task("T-OFF", actor="agent-impl")
    res_off = svc_off.submit(
        _complete_env("T-OFF", [{"path": "src/b.py", "content": "b=1\n"}]), actor="agent-impl"
    )
    assert res_off["status"] == "accepted"

    svc_adv = _make_ws(tmp_path / "adv", mode="advisory")
    svc_adv.create_task("T-ADV", "impl", "Adv", description="Adv. Aceite: ok.", outputs=["src/a.py"])
    svc_adv.claim_task("T-ADV", actor="agent-impl")
    res_adv = svc_adv.submit(
        _complete_env("T-ADV", [{"path": "src/b.py", "content": "b=1\n"}]), actor="agent-impl"
    )
    assert res_adv["status"] == "accepted"
    events = parse_event_store(tmp_path / "adv")
    comp = next(e for e in reversed(events) if e["action"] == "complete")
    assert comp["delivery"]["scope_warnings"] == ["src/b.py"]
    rc = review_context(tmp_path / "adv", "T-ADV", "agent-qa")
    assert rc["delivery"]["scope_warnings"] == ["src/b.py"]


def test_07_missing_policy_key_defaults_to_advisory(tmp_path: Path) -> None:
    svc = _make_ws(tmp_path, mode=None)
    svc.create_task("T-DEF", "impl", "Default", description="Def. Aceite: ok.", outputs=["src/a.py"])
    svc.claim_task("T-DEF", actor="agent-impl")
    res = svc.submit(
        _complete_env("T-DEF", [{"path": "src/b.py", "content": "b=1\n"}]), actor="agent-impl"
    )
    assert res["status"] == "accepted"
    events = parse_event_store(tmp_path)
    comp = next(e for e in reversed(events) if e["action"] == "complete")
    assert comp["delivery"]["scope_warnings"] == ["src/b.py"]


def test_08_historical_translation_and_hotfix_fixtures(tmp_path: Path) -> None:
    # Translation fixture: declared only .en.md, updated both .en.md and .md
    svc_adv = _make_ws(tmp_path / "hist_adv", mode="advisory")
    svc_adv.create_task(
        "T-I18N",
        "spec",
        "Translate guide",
        description="Translate. Aceite: ok.",
        outputs=["docs/guide.en.md"],
    )
    svc_adv.claim_task("T-I18N", actor="agent-spec")
    res = svc_adv.submit(
        _complete_env(
            "T-I18N",
            [
                {"path": "docs/guide.en.md", "content": "# Guide\n"},
                {"path": "docs/guide.md", "content": "# Guia\n"},
            ],
        ),
        actor="agent-spec",
    )
    assert res["status"] == "accepted"
    rc = review_context(tmp_path / "hist_adv", "T-I18N", "agent-qa")
    assert rc["delivery"]["scope_warnings"] == ["docs/guide.md"]

    # Neighboring module fixture under enforce -> rejects with TASK_SCOPE_VIOLATION
    svc_enf = _make_ws(tmp_path / "hist_enf", mode="enforce")
    svc_enf.create_task(
        "T-FIX", "impl", "Fix module", description="Fix. Aceite: ok.", outputs=["src/mod_a.py"]
    )
    svc_enf.claim_task("T-FIX", actor="agent-impl")
    with pytest.raises(ESAAError) as exc:
        svc_enf.submit(
            _complete_env(
                "T-FIX",
                [
                    {"path": "src/mod_a.py", "content": "a=1\n"},
                    {"path": "src/mod_b.py", "content": "b=2\n"},
                ],
            ),
            actor="agent-impl",
        )
    assert exc.value.code == "TASK_SCOPE_VIOLATION"
    assert "src/mod_b.py" in exc.value.message


def test_09_admission_and_two_branch_recovery(tmp_path: Path) -> None:
    svc = _make_ws(tmp_path, mode="enforce")
    svc.create_task("T-ADM", "impl", "Adm", description="Adm. Aceite: ok.", outputs=["src/a.py"])
    svc.claim_task("T-ADM", actor="agent-impl")
    ctx = svc.dispatch_context(
        "T-ADM",
        actor="agent-impl",
        candidate=_complete_env("T-ADM", [{"path": "src/hack.py", "content": "x=1\n"}]),
    )
    assert ctx["admission"]["status"] == "blocked"
    assert any(r.get("code") == "TASK_SCOPE_VIOLATION" for r in ctx["admission"]["requirements"])

    cat = catalogue("TASK_SCOPE_VIOLATION")
    assert cat["known"] is True
    branches = cat["recovery"]["branches"]
    steps = {b["step"]: b["requires_human"] for b in branches}
    assert steps == {
        "restrict_paths_to_task_outputs_or_targets": False,
        "request_task_amend_from_operator": True,
    }


def test_10_executable_verification_rejects_before_docker(tmp_path: Path) -> None:
    from esaa.verification_candidate import prepare_candidate

    svc = _make_ws(tmp_path, mode="enforce")
    cfg = {
        "checks": [
            {
                "id": "chk",
                "image": "alpine@sha256:" + "0" * 64,
                "command": ["true"],
                "inputs": ["src/**"],
                "cwd": ".",
                "timeout_seconds": 10,
                "memory_mb": 64,
                "cpus": 1,
                "pids_limit": 16,
                "workspace_mb": 8,
                "log_bytes": 1024,
            }
        ]
    }
    svc.verification_enable(cfg)
    svc.create_task(
        "T-VER",
        "impl",
        "Ver",
        description="Ver. Aceite: ok.",
        outputs=["src/a.py"],
        executable_checks=["chk"],
    )
    svc.claim_task("T-VER", actor="agent-impl")
    events = parse_event_store(tmp_path)
    with pytest.raises(ESAAError) as exc:
        prepare_candidate(
            tmp_path,
            events,
            "agent-impl",
            _complete_env("T-VER", [{"path": "src/hack.py", "content": "x=1\n"}]),
        )
    assert exc.value.code == "TASK_SCOPE_VIOLATION"


def test_11_historical_replay_unaffected_and_bootstrap_default_enforce(tmp_path: Path) -> None:
    bootstrap_workspace(tmp_path, profile="public")
    pol = yaml.safe_load((tmp_path / ".roadmap" / "RUNTIME_POLICY.yaml").read_text(encoding="utf-8"))
    assert pol["task_write_scope"] == "enforce"

    svc = ESAAService(tmp_path)
    svc.init()
    # Temporarily advisory to record an out-of-scope historical delivery, then switch to enforce and verify replay
    pol["task_write_scope"] = "advisory"
    (tmp_path / ".roadmap" / "RUNTIME_POLICY.yaml").write_text(
        yaml.safe_dump(pol, sort_keys=False), encoding="utf-8"
    )
    svc.create_task("T-HIST", "impl", "Hist", description="Hist. Aceite: ok.", outputs=["src/a.py"])
    svc.claim_task("T-HIST", actor="agent-impl")
    svc.submit(
        _complete_env("T-HIST", [{"path": "src/b.py", "content": "b=1\n"}]), actor="agent-impl"
    )
    pol["task_write_scope"] = "enforce"
    (tmp_path / ".roadmap" / "RUNTIME_POLICY.yaml").write_text(
        yaml.safe_dump(pol, sort_keys=False), encoding="utf-8"
    )
    assert svc.verify_full()["verify_status"] == "ok"
