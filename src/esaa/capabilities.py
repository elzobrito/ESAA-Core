"""Read-only, scoped capability checks. A successful probe grants no authority."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .context_guard import contract_digest
from .errors import ESAAError
from .identity import reject_orchestrator_impersonation, resolve_principal
from .provenance import resolve_runner
from .runtime_policy import (
    require_operator_runner,
    resolve_role,
    review_authorization_mode,
    validate_runner_id,
)
from .store_runtime import parse_event_store

Row = dict[str, Any]
OPERATOR_COMMANDS = (
    "activity clear",
    "hotfix create",
    "issue resolve",
    "lesson approve",
    "lesson reject",
    "reject",
    "store repair",
    "task amend",
    "task create",
    "task release",
    "task set-limits",
)
OPERATIONS = ("claim", "complete", "review", "issue.report", "verification.run", *OPERATOR_COMMANDS)
_DENIALS = {
    "ACTOR_AUTH_FAILED",
    "ACTOR_NOT_REGISTERED",
    "ACTOR_BOOTSTRAP_REQUIRED",
    "AUTH_REPLAY",
    "AUTH_SIGNATURE_INVALID",
    "AUTH_EPOCH_UNSUPPORTED",
    "PRINCIPAL_UNBOUND",
    "REVIEW_ROLE_VIOLATION",
    "SELF_REVIEW_FORBIDDEN",
    "LOCK_VIOLATION",
    "ORCHESTRATOR_IMPERSONATION",
    "OPERATOR_REQUIRED",
    "RUNNER_UNKNOWN",
    "RUNNER_INVALID",
    "BOUNDARY_VIOLATION",
}


def _failure(code: str) -> Row:
    return dict(authorization="denied" if code in _DENIALS else "blocked", can_execute=False, error_code=code)


def _probe(
    root: Path, actor: str, task_id: str, operation: str | None, candidate: Row | None, auth: Row | None
) -> Row:
    from .service import ESAAService

    svc = ESAAService(root)
    if candidate is not None:
        event = candidate.get("activity_event")
        if not isinstance(event, dict) or event.get("task_id") != task_id:
            return _failure("SCHEMA_INVALID")
        if operation is None and event.get("action") == "issue.report":
            operation = "issue.report"
    if operation in ("verification.run", "issue.report"):
        if auth is not None:
            return _failure("INVALID_ARGUMENT")
        if candidate is None:
            return dict(
                operation=operation,
                authorization="conditional",
                missing_inputs=["candidate"],
                can_execute=False,
            )
        if operation == "verification.run":
            probe = svc.verification_run(task_id, candidate, actor, dry_run=True)
        else:
            if candidate["activity_event"].get("action") != "issue.report":
                return _failure("SCHEMA_INVALID")
            probe = svc.submit(candidate, actor=actor, dry_run=True)
        if probe.get("status") != "dry_run":
            return _failure("REQUEST_CONFLICT")
        return dict(operation=operation, authorization="allowed", can_execute=True, proof="dry_run")
    ctx = svc.dispatch_context(task_id, actor=actor, candidate=candidate, authorization=auth)
    admission = ctx["admission"]
    action = ctx["expected_action"]
    if operation and operation != action:
        return dict(_failure("INVALID_TRANSITION"), operation=operation, expected_action=action)
    unmet = [
        {k: r[k] for k in ("key", "state", "source", "code")}
        for r in admission["requirements"]
        if r["state"] != "met"
    ]
    result: Row = dict(
        operation=action,
        admission_status=admission["status"],
        signature_required=admission["signature_required"],
        requirements=unmet,
        missing_inputs=ctx["missing_inputs"],
        next_operation=ctx["next_operation"],
        can_execute=False,
    )
    if (
        admission["status"] == "ready"
        and ctx["ready_to_submit"]
        and any(
            r["key"] == "intent" and r["source"] == "dry_run" and r["state"] == "met"
            for r in admission["requirements"]
        )
    ):
        result.update(
            authorization="allowed",
            can_execute=True,
            proof="dry_run",
            context_token=admission["context_token"],
        )
    elif admission["status"] == "blocked":
        blockers = [r for r in unmet if r["key"] not in ctx["missing_inputs"]]
        code = next((r["code"] for r in blockers if r["code"] in _DENIALS), None)
        result.update(_failure(code or (blockers[0]["code"] if blockers else "WORKFLOW_GATE_VIOLATION")))
    else:
        result["authorization"] = {"terminal": "not_applicable", "needs_input": "conditional"}.get(
            admission["status"], "unknown"
        )
    return result


def effective(
    root: Path,
    events: list[Row],
    policy: Row,
    registry: Row,
    actor: str,
    task_id: str | None,
    operation: str | None,
    candidate: Row | None,
    authorization: Row | None,
    revision: str,
) -> Row:
    runner = resolve_runner()["runner_id"]
    info: Row = dict(
        actor=actor,
        runner_id=runner,
        task_id=task_id,
        operation=operation,
        last_event_seq=events[-1]["event_seq"] if events else 0,
        can_execute=False,
        authorization="conditional",
    )
    try:
        require_operator_runner(root, "operator commands")
        info["operator_gate"] = dict(passed=True, commands=OPERATOR_COMMANDS)
    except ESAAError as exc:
        info["operator_gate"] = dict(passed=False, commands=OPERATOR_COMMANDS, error_code=exc.code)
    if operation in OPERATOR_COMMANDS:
        if not info["operator_gate"]["passed"]:
            info.update(_failure(info["operator_gate"]["error_code"]))
        else:
            info.update(next_operation="validate_operator_input", missing_inputs=["command_arguments"])
    else:
        try:
            validate_runner_id(runner, root, policy)
            reject_orchestrator_impersonation(actor)
            if registry["active"]:
                principal = resolve_principal(registry, actor)
                info.update(
                    canonical_actor=principal["actor_id"],
                    role=principal["role"],
                    registered_scope=principal["authorization_scope"],
                )
            else:
                info.update(canonical_actor=actor, role=resolve_role(actor, root=root))
            review_mode = "signed" if registry["active"] else review_authorization_mode(policy)
            role_eligible = (
                (info["role"] == "qa" and "review" in info["registered_scope"])
                if registry["active"]
                else (review_mode != "qa_role" or info["role"] in {"qa", "orchestrator"})
            )
            info.update(
                review_role_gate=dict(mode=review_mode, passed=role_eligible),
                signature_required_for=["claim", "complete", "review"] if registry["active"] else [],
            )
            if not task_id and operation == "review" and not role_eligible:
                info.update(_failure("REVIEW_ROLE_VIOLATION"))
            elif task_id:
                info.update(_probe(root, actor, task_id, operation, candidate, authorization))
            else:
                info.update(missing_inputs=["task_id"], next_operation="select_task")
        except ESAAError as exc:
            info.update(_failure(exc.code))
    if events != parse_event_store(root) or revision != contract_digest(root):
        return _failure("STALE_STATE_HASH")
    return info
