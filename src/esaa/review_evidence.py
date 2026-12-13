"""Resolve explicit acceptance links within a single completed delivery."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from .errors import ESAAError
from .file_effects import ARTIFACT_DIR, read_artifact
from .task_readiness import acceptance_criteria

Row = dict[str, Any]


def artifact_matches(root: Path, effect: Row) -> bool | None:
    if not effect.get("artifact_path"):
        return None
    try:
        relative = effect["artifact_path"]
        path = root / relative
        if path.is_symlink() or not path.resolve().is_relative_to((root / ARTIFACT_DIR).resolve()):
            return False
        artifact = read_artifact(root, relative)
        return all(artifact[key] == effect[key] for key in ("path", "after_sha256", "artifact_sha256"))
    except (ESAAError, OSError, LookupError, ValueError, TypeError, AttributeError, RuntimeError):
        return False


def evidence_map(task: Row, declared: Row, files: list[Row], execution: Row | None) -> Row:
    paths = {f["path"]: f for f in files}
    passed = execution if execution and execution.get("status") == "passed_at_completion" else None
    criteria = acceptance_criteria(task)
    links: dict[str, list[str]] = {f"AC{i}": [] for i in range(1, len(criteria) + 1)}
    invalid = []
    for check in declared.get("checks", []):
        if not isinstance(check, str) or not re.match(r"^AC[0-9]+:", check):
            continue
        key, _, ref = check.partition(":")
        if key not in links:
            invalid.append(check)
        elif ref not in links[key]:
            links[key].append(ref)
    rows = []
    for (key, refs), criterion in zip(links.items(), criteria, strict=True):
        evidence = []
        inspect = []
        run = None
        for ref in refs:
            kind, _, value = ref.partition(":")
            status = "invalid"
            if kind == "file" and value in paths:
                inspect.append(value)
                verified = paths[value]["artifact_verified"]
                status = "artifact_verified" if verified else "unavailable"
            elif kind == "run" and passed and value in passed["checks"]:
                status = "passed_at_completion"
                run = passed["run_id"]
            elif kind == "note" and value.strip():
                status = "declared"
            evidence.append(dict(kind=kind, reference=value, status=status))
        states = {e["status"] for e in evidence}
        if not states:
            gap = "manual_mapping_required"
        elif states & {"invalid", "unavailable"}:
            gap = "unresolved_reference"
        elif states == {"declared"}:
            gap = "declaration_only"
        else:
            gap = None
        rows.append(
            dict(
                criterion_id=key,
                criterion=criterion,
                evidence=evidence,
                evidence_to_inspect=inspect,
                execution_id=run,
                gap=gap,
            )
        )
    return dict(
        criteria=rows,
        unknown_criterion_links=invalid,
        coverage=dict(
            total=len(rows),
            linked=sum(r["gap"] is None for r in rows),
            needs_attention=[r["criterion_id"] for r in rows if r["gap"]],
        ),
    )
