"""AUD-O0-010 (GOV-02) - admissao de claim: dependencias e supersedencia."""

from __future__ import annotations

from typing import Any

from .errors import ESAAError
from .reject_codes import DEPENDENCY_NOT_DONE, TASK_SUPERSEDED


def claim_requirements(statuses: dict[str, str], task: dict[str, Any]) -> list[dict[str, Any]]:
    """Single admission rule for discovery, dispatch and submission."""
    items = []
    for replacement in task.get("superseded_by") or []:
        items.append(
            dict(
                key="superseded_by",
                task_id=replacement,
                state="unmet",
                observed="superseded",
                code=TASK_SUPERSEDED,
                source="roadmap",
            )
        )
    for dep in task.get("depends_on") or []:
        status = statuses.get(dep, "unknown")
        items.append(
            dict(
                key="dependency",
                task_id=dep,
                observed=status,
                source="roadmap",
                state="met" if status == "done" else "unmet",
                code=None if status == "done" else DEPENDENCY_NOT_DONE,
            )
        )
    return items


def assert_claim_admissible(tasks: list[dict[str, Any]], task: dict[str, Any]) -> None:
    checks = claim_requirements({t["task_id"]: t["status"] for t in tasks}, task)
    superseded_by = [r["task_id"] for r in checks if r["code"] == TASK_SUPERSEDED]
    if superseded_by:
        raise ESAAError(
            TASK_SUPERSEDED,
            f"task {task['task_id']} is superseded by: {', '.join(sorted(superseded_by))}",
            penalizes_counter=False,
        )
    pending = [f"{r['task_id']}={r['observed']}" for r in checks if r["code"] == DEPENDENCY_NOT_DONE]
    if pending:
        raise ESAAError(
            DEPENDENCY_NOT_DONE,
            f"task {task['task_id']} has unmet dependencies: {', '.join(pending)}",
            penalizes_counter=False,
        )
