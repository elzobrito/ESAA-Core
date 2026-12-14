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
        folder = root / ARTIFACT_DIR
        if path.is_symlink() or path.parent != folder or folder.resolve() != root.resolve() / ARTIFACT_DIR:
            return False
        if not path.exists():
            return None
        if not path.is_file():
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
            details: Row = {}
            status = "invalid"
            if kind == "file" and value in paths:
                inspect.append(value)
                row = paths[value]
                details = {
                    k: row[k]
                    for k in ("source", "expected_sha256", "observed_sha256", "checkout_matches", "integrity")
                    if k in row
                }
                integrity = row.get(
                    "integrity", "artifact_verified" if row["artifact_verified"] else "unavailable"
                )
                status = integrity if integrity in {"artifact_verified", "checkout_match"} else "unavailable"
            elif kind == "run" and passed and value in passed["checks"]:
                status = "passed_at_completion"
                run = passed["run_id"]
            elif kind == "note" and value.strip():
                status = "declared"
            evidence.append(dict(kind=kind, reference=value, status=status, **details))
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


def delivery_integrity(root: Path, completed: Row, effects: list[Row], outputs: list[str]) -> Row:
    """Correlate only recorded effects; a working tree match alone is not delivery."""
    from .git_provenance import checkout_digest

    delivery = completed.get("delivery", {})
    recorded = {item["path"]: item for item in delivery.get("outputs", [])}
    writes = {item["path"]: item for item in effects}
    rows = []
    for path in dict.fromkeys([*writes, *outputs, *recorded]):
        entry = recorded.get(path, {})
        effect = writes.get(path)
        verified = artifact_matches(root, effect) if effect else None
        expected = effect["after_sha256"] if effect else entry.get("sha256")
        external = effect and effect.get("effect_scope") == "external"
        current = dict(status="unavailable", sha256=None) if external else checkout_digest(root, path)
        match = None
        if expected and current["sha256"]:
            match = expected == current["sha256"]
        if delivery and (
            (effect and (entry.get("source") != "effect" or expected != entry.get("sha256")))
            or (not effect and entry.get("source") == "effect")
        ):
            status = "record_mismatch"
        elif not effect:
            status = "no_effect"
        elif verified:
            status = "artifact_verified"
        elif verified is False:
            status = "artifact_invalid"
        elif match:
            status = "checkout_match"
        else:
            status = "unavailable"
        rows.append(
            dict(
                path=path,
                declared=path in outputs,
                has_effect=effect is not None,
                sha256=expected,
                expected_sha256=expected,
                observed_sha256=current["sha256"],
                checkout_status=current["status"],
                checkout_matches=match,
                artifact_verified=verified,
                integrity=status,
                source=(
                    "artifact"
                    if status == "artifact_verified"
                    else "checkout" if status == "checkout_match" else "none"
                ),
            )
        )
    result: Row = dict(
        git=delivery.get("git", dict(status="unknown", dirty=None, base_commit=None)), outputs=rows
    )
    if delivery.get("scope_warnings"):
        result["scope_warnings"] = list(delivery["scope_warnings"])
    return result
