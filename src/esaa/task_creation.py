from __future__ import annotations

from pathlib import Path
from typing import Any

from .errors import ESAAError
from .task_readiness import assess
from .validator import validate_boundary_grant, validate_g07_task_create_payload


def build_task_create_payload(
    *,
    task_id: str,
    task_kind: str,
    title: str,
    description: str | None = None,
    outputs: list[str] | None = None,
    depends_on: list[str] | None = None,
    targets: list[str] | None = None,
    boundary_grant: list[str] | None = None,
    task_type: str | None = None,
    acceptance_criteria: list[str] | None = None,
    required_review_mode: str | None = None,
    supersedes: list[str] | None = None,
    existing_task_ids: set[str] | None = None,
    resource_limits: dict[str, int] | None = None,
) -> dict[str, Any]:
    task_id = task_id.strip()
    title = title.strip()
    description = description.strip() if description is not None else None
    outputs = [item.strip() for item in (outputs or [])]
    depends_on = [item.strip() for item in (depends_on or [])]
    targets = [item.strip() for item in (targets or [])]
    boundary_grant = validate_boundary_grant(boundary_grant) if boundary_grant else None
    task_type = task_type.strip() if task_type else None
    acceptance_criteria = [item.strip() for item in (acceptance_criteria or [])]
    required_review_mode = required_review_mode.strip() if required_review_mode else None
    supersedes = [item.strip() for item in (supersedes or [])]

    if task_kind not in {"spec", "impl", "qa"}:
        raise ESAAError("SCHEMA_INVALID", f"invalid task_kind: {task_kind}")
    if not task_id:
        raise ESAAError("SCHEMA_INVALID", "task_id is required")
    if not title:
        raise ESAAError("SCHEMA_INVALID", "title is required")

    payload = {
        "task_id": task_id,
        "task_kind": task_kind,
        "title": title,
        "description": description or title,
        "depends_on": depends_on,
        "targets": targets,
        "outputs": {"files": outputs},
    }
    if resource_limits is not None:
        from .task_resource_limits import _validate

        try:
            payload["resource_limits"] = _validate(resource_limits, name="resource_limits", require_all=False)
        except ValueError as exc:
            raise ESAAError("RESOURCE_LIMIT_INVALID", str(exc)) from exc
    if boundary_grant:
        payload["boundary_grant"] = boundary_grant
    if task_type:
        payload["task_type"] = task_type
    if acceptance_criteria:
        payload["acceptance_criteria"] = acceptance_criteria
    if required_review_mode:
        payload["required_review_mode"] = required_review_mode
    if supersedes:
        payload["supersedes"] = supersedes

    validate_g07_task_create_payload(payload, existing_task_ids or set())
    return payload


def lint_task(
    root: Path, task_id: str, events: list[dict[str, Any]], tasks: list[dict[str, Any]]
) -> dict[str, Any]:
    """Check structure and task readiness. Never execute a referenced program."""
    from graphlib import CycleError, TopologicalSorter

    from .boundary_paths import is_path_like_scope
    from .runtime_policy import load_policy
    from .store import load_agent_contract
    from .validator import _validate_boundaries
    from .verification_config import validate_check_ids

    index = {t["task_id"]: t for t in tasks}
    if task_id not in index:
        raise ESAAError("TASK_NOT_FOUND", "unknown task")
    t = index[task_id]
    policy = load_policy(root)
    findings = []

    def report(field: str, code: str, fix: str, severity: str = "error") -> None:
        findings.append(dict(field=field, code=code, suggestion=fix, severity=severity))

    if not t.get("description") or t["description"] == t.get("title"):
        report("description", "OBJECTIVE", "Describe expected behavior", "warning")
    graph: dict[str, list[str]] = {}
    pending = [task_id]
    while pending:
        key = pending.pop()
        if key in graph:
            continue
        if key not in index:
            report("depends_on", "UNKNOWN_TASK", f"Resolve missing dependency {key}")
            continue
        graph[key] = index[key].get("depends_on", [])
        pending.extend(graph[key])
    try:
        TopologicalSorter(graph).prepare()
    except CycleError:
        report("depends_on", "CYCLE", "Remove circular dependency")
    for ref in t.get("targets", []):
        if "://" in ref:
            continue
        if not is_path_like_scope(ref):
            report(
                "targets",
                "NON_PATH_TARGET",
                f"Replace non-path target {ref!r} with a path, glob, or directory prefix",
                "warning",
            )
        path = (root / ref).resolve()
        if not path.is_relative_to(root.resolve()) or not path.exists():
            report("targets", "REFERENCE", f"Confirm local reference {ref}", "warning")
    outputs = t.get("outputs", {}).get("files", [])
    if not outputs and t["task_kind"] == "impl":
        report("outputs.files", "NO_OUTPUT", "Specify intended files", "warning")
    contract = load_agent_contract(root)
    for output in outputs:
        try:
            _validate_boundaries([{"path": output}], contract, t)
        except ESAAError as exc:
            report("outputs.files", exc.code, f"Align {output} with authorized boundaries")
    if t.get("executable_checks"):
        try:
            validate_check_ids(t["executable_checks"], events)
        except ESAAError as exc:
            report("executable_checks", exc.code, "Use configured check IDs")
    lint_errors = [f for f in findings if f["severity"] == "error"]
    readiness = assess(t, policy, lint_errors=lint_errors)
    if any(g["code"] == "CRITERIA" for g in readiness["findings"]):
        report("acceptance_criteria", "CRITERIA", "Provide measurable acceptance criteria", "warning")
    if readiness["blocked"]:
        codes = {g["code"] for g in readiness["findings"]}
        findings = [f for f in findings if f["code"] not in codes] + readiness["findings"]
    return dict(
        task_id=task_id,
        structural_only=False,
        readiness=readiness,
        findings=findings,
        valid=not readiness["blocked"] and not any(f["severity"] == "error" for f in findings),
    )


def lint_and_check_create(
    root: Path,
    task_id: str,
    events: list[dict[str, Any]],
    tasks: list[dict[str, Any]],
    policy: dict[str, Any],
) -> dict[str, Any] | None:
    """Run task lint on creation preview; enforce in strict task_readiness mode."""
    try:
        lint = lint_task(root, task_id, events, tasks)
    except ESAAError as exc:
        if exc.code in {"WORKSPACE_INVALID", "GOVERNANCE_FILES_MISSING"}:
            return None
        raise
    if policy.get("task_readiness") == "strict" and not lint["valid"]:
        raise ESAAError(
            "TASK_NOT_SELF_CONTAINED",
            f"task create rejected by strict readiness/lint: {lint['findings']}",
            penalizes_counter=False,
        )
    return lint
