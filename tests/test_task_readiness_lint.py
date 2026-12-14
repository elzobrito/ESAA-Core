"""Tests for lint/readiness alignment and non-path target warnings (A6)."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from esaa.bootstrap import bootstrap_workspace
from esaa.errors import ESAAError
from esaa.service import ESAAService


def _ws(tmp_path: Path, readiness: str = "advisory") -> ESAAService:
    bootstrap_workspace(tmp_path, profile="public")
    pol_path = tmp_path / ".roadmap" / "RUNTIME_POLICY.yaml"
    pol = yaml.safe_load(pol_path.read_text(encoding="utf-8"))
    pol["task_readiness"] = readiness
    pol_path.write_text(yaml.safe_dump(pol, sort_keys=False), encoding="utf-8")
    svc = ESAAService(tmp_path)
    svc.init()
    return svc


def test_impl_output_outside_boundary_makes_readiness_insufficient(tmp_path: Path) -> None:
    svc = _ws(tmp_path, readiness="advisory")
    res = svc.create_task(
        "T-BAD",
        "impl",
        "Bad output",
        description="Write docs/a.md. Aceite: docs/a.md exists.",
        outputs=["docs/a.md"],
    )
    assert res["lint"]["valid"] is False
    assert res["lint"]["readiness"]["sufficient"] is False
    assert any(f["code"] == "BOUNDARY_VIOLATION" for f in res["lint"]["readiness"]["findings"])
    from esaa.projector import materialize
    from esaa.store_runtime import parse_event_store
    from esaa.task_creation import lint_task

    events = parse_event_store(tmp_path)
    lint = lint_task(tmp_path, "T-BAD", events, materialize(events)[0]["tasks"])
    assert lint["valid"] is False
    assert lint["readiness"]["sufficient"] is False


def test_strict_readiness_rejects_create_with_lint_error(tmp_path: Path) -> None:
    svc = _ws(tmp_path, readiness="strict")
    with pytest.raises(ESAAError) as exc:
        svc.create_task(
            "T-STRICT-BAD",
            "impl",
            "Bad strict",
            description="Write docs/a.md. Aceite: docs/a.md exists.",
            outputs=["docs/a.md"],
        )
    assert exc.value.code == "TASK_NOT_SELF_CONTAINED"


def test_non_path_targets_emit_warning_without_blocking(tmp_path: Path) -> None:
    svc = _ws(tmp_path, readiness="advisory")
    res = svc.create_task(
        "T-WARN",
        "impl",
        "Free targets",
        description="Implement feature. Aceite: src/ok.py exists.",
        outputs=["src/ok.py"],
        targets=["documentation", "src/content/posts/pt/<slug-pt>.md"],
    )
    assert res["status"] == "accepted"
    warn_codes = [f["code"] for f in res["lint"]["findings"] if f["severity"] == "warning"]
    assert warn_codes.count("NON_PATH_TARGET") == 2
