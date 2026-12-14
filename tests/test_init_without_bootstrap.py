"""Tests for GOVERNANCE_FILES_MISSING when init runs without bootstrap (A7)."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path


def _cli(root: Path, *args: str) -> tuple[int, dict]:
    proc = subprocess.run(
        [sys.executable, "-m", "esaa", "--root", str(root), "--runner", "human-terminal", *args],
        text=True,
        capture_output=True,
    )
    raw = (proc.stdout or proc.stderr).strip()
    return proc.returncode, json.loads(raw)


def test_init_without_bootstrap_reports_governance_files_missing(tmp_path: Path) -> None:
    rc_init, init_out = _cli(tmp_path, "init")
    assert rc_init == 0
    assert init_out.get("missing_governance_files")
    assert "bootstrap" in init_out.get("warning", "")

    rc_claim, claim_out = _cli(tmp_path, "--recovery", "claim", "T-1", "--actor", "agent-impl")
    assert rc_claim == 1
    assert claim_out["error_code"] == "GOVERNANCE_FILES_MISSING"
    assert claim_out["recovery"]["step"] == "run_bootstrap"

    rc_doc, doc_out = _cli(tmp_path, "--recovery", "doctor")
    assert rc_doc == 0
    assert doc_out["operations"]["submit"]["next_step"] == "bootstrap --profile public"
    assert any(f["code"] == "GOVERNANCE_FILES_MISSING" for f in doc_out["findings"])
    assert any(
        f.get("recovery", {}).get("step") == "run_bootstrap"
        for f in doc_out["findings"]
        if f["code"] == "GOVERNANCE_FILES_MISSING"
    )

    rc_rec, rec_out = _cli(tmp_path, "recovery", "GOVERNANCE_FILES_MISSING")
    assert rc_rec == 0
    assert rec_out["known"] is True
    assert rec_out["recovery"]["step"] == "run_bootstrap"


def test_bootstrap_then_init_and_claim_succeeds(tmp_path: Path) -> None:
    rc_b, _ = _cli(tmp_path, "bootstrap", "--profile", "public")
    assert rc_b == 0
    rc_i, init_out = _cli(tmp_path, "init")
    assert rc_i == 0
    assert "missing_governance_files" not in init_out
    rc_tc, _ = _cli(
        tmp_path,
        "task",
        "create",
        "T-1",
        "--kind",
        "impl",
        "--title",
        "Demo",
        "--description",
        "Write src/a.py. Aceite: src/a.py exists.",
        "--output",
        "src/a.py",
    )
    assert rc_tc == 0
    rc_cl, claim_out = _cli(tmp_path, "claim", "T-1", "--actor", "agent-impl")
    assert rc_cl == 0
    assert claim_out["status"] == "accepted"
