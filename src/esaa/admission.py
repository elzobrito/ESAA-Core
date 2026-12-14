"""Read-only admission for one concrete dispatch. Submission remains authoritative."""

from __future__ import annotations

import shlex
import sys
from copy import deepcopy
from pathlib import Path
from typing import Any

from .constants import PACKAGE_VERSION
from .context_guard import contract_digest, guard_token
from .dispatch import _dispatch_actor
from .errors import ESAAError
from .identity import last_transition_principal, project_registry, resolve_principal
from .provenance import resolve_runner
from .queries import review_context
from .runtime_policy import (
    is_blocked_by_max_attempts,
    load_policy,
    review_authorization_mode,
    review_runner_separation_mode,
    runner_validation_mode,
    task_write_scope_mode,
    validate_runner_id,
)
from .task_readiness import assess as assess_readiness
from .task_resource_limits import resolve_task_limits
from .validator import find_task_scope_violations, resource_limits_from_policy
from .verification_candidate import prepare_candidate
from .verification_gate import validate_evidence


class Assessment:
    def __init__(self, conditions: list[dict[str, Any]], operation: str):
        self.requirements = conditions
        self.status = "ready"
        self.operation = operation
        self.missing: list[str] = []
        if any(r["state"] != "met" for r in conditions):
            self.status = "blocked"

    def require(
        self,
        key: str,
        source: str,
        code: str | None = None,
        *,
        status: str = "blocked",
        operation: str = "dispatch-context",
        observed: Any = None,
    ) -> None:
        state = "met" if code is None else "unknown" if status == "unknown" else "unmet"
        self.requirements.append(dict(key=key, source=source, state=state, code=code, observed=observed))
        if code is None:
            return
        if status == "needs_input" and key not in self.missing:
            self.missing.append(key)
        priority = ["ready", "needs_input", "unknown", "blocked"]
        if priority.index(status) > priority.index(self.status):
            self.status = status
            self.operation = operation


def _completion(
    a: Assessment,
    ctx: dict[str, Any],
    task: dict[str, Any],
    policy: dict[str, Any],
    candidate: dict[str, Any] | None,
    root: Path,
    events: list[dict[str, Any]],
    actor: str,
) -> None:
    try:
        ctx["effective_limits"] = resolve_task_limits(
            resource_limits_from_policy(policy),
            policy.get("resource_limit_caps"),
            task.get("resource_limits"),
        )
    except ValueError:
        a.require("limits", "policy", "RESOURCE_LIMIT_INVALID")
    if candidate is None:
        a.require("candidate", "task", "INPUT_INVALID", status="needs_input", operation="prepare_candidate")
        a.require(
            "verification.checks",
            "contract",
            "MISSING_VERIFICATION",
            status="needs_input",
            operation="prepare_candidate",
            observed=ctx.get("minimum_checks"),
        )
        if task.get("executable_checks"):
            a.require(
                "verification.execution_id",
                "catalog",
                "VERIFICATION_REQUIRED",
                status="needs_input",
                operation="prepare_candidate",
            )
        return
    event = candidate.get("activity_event", {})
    verification = event.get("verification") or {}
    if not isinstance(verification, dict):
        a.require("verification", "schema", "SCHEMA_INVALID", operation="correct_candidate")
        return
    checks = verification.get("checks")
    if not isinstance(checks, list) or len(checks) < ctx.get("minimum_checks", 1):
        a.require(
            "verification.checks",
            "contract",
            "MISSING_VERIFICATION",
            status="needs_input",
            operation="prepare_candidate",
        )
        return
    scope_mode = task_write_scope_mode(policy)
    cand_updates = candidate.get("file_updates")
    if scope_mode != "off" and isinstance(cand_updates, list) and cand_updates:
        try:
            scope_violations = find_task_scope_violations(cand_updates, task)
        except ESAAError as exc:
            a.require("file_updates", "task", exc.code, operation="correct_candidate")
            return
        if scope_violations:
            if scope_mode == "enforce":
                a.require(
                    "file_updates",
                    "task",
                    "TASK_SCOPE_VIOLATION",
                    operation="correct_candidate",
                    observed=scope_violations,
                )
            else:
                ctx["scope_warnings"] = scope_violations
    if task.get("executable_checks"):
        try:
            candidate = {k: v for k, v in candidate.items() if k != "request_id"}
            if not verification.get("execution_id"):
                prepare_candidate(root, events, actor, deepcopy(candidate))
            validate_evidence(root, events, actor, deepcopy(candidate))
            a.require("verification.execution_id", "catalog", observed=verification["execution_id"])
        except ESAAError as exc:
            rerun = exc.code in {"VERIFICATION_REQUIRED", "VERIFICATION_FAILED", "VERIFICATION_STALE"}
            a.require(
                "verification.execution_id",
                "catalog",
                exc.code,
                status="needs_input" if rerun else "blocked",
                operation="verification.run" if rerun else "correct_candidate",
            )


def assess(
    root: Path,
    ctx: dict[str, Any],
    task: dict[str, Any],
    roadmap: dict[str, Any],
    events: list[dict[str, Any]],
    contract: dict[str, Any],
    actor: str | None,
    candidate: dict[str, Any] | None,
    authorization: dict[str, Any] | None,
    contract_hash: str,
) -> dict[str, Any]:
    action = ctx["expected_action"]
    tid = task["task_id"]
    run = roadmap["meta"]["run"]
    runner = resolve_runner()["runner_id"]
    prior = ctx.get("admission", {})
    a = Assessment(prior.get("requirements", []), prior.get("next_operation", action))
    registry = project_registry(events)
    signed = registry["active"]
    suggested = (
        task.get("assigned_to")
        if action == "complete"
        else (
            ctx.get("reviewer_candidate")
            if action == "review"
            else _dispatch_actor(root, task["task_kind"]) if action == "claim" else None
        )
    )
    chosen = actor if actor is not None else suggested
    admission: dict[str, Any] = dict(
        version=1,
        action=action,
        actor=chosen,
        suggested_actor=suggested,
        actor_source="explicit" if actor is not None else "suggested",
        runner=runner,
        runner_validation="unknown",
        runtime=PACKAGE_VERSION,
        root=str(root.resolve()),
        contract_version=contract.get("meta", {}).get("contract_version"),
        contract_sha256=contract_hash,
        projection_sha256=run["projection_hash_sha256"],
        last_event_seq=run["last_event_seq"],
        signature_required=signed and action != "none",
        requirements=a.requirements,
        argv=None,
    )
    ctx.update(admission=admission, next_command=None, next_command_argv=None, ready_to_submit=False)
    if action == "none":
        admission.update(status="terminal", next_operation=None)
        ctx.update(next_operation=None, missing_inputs=[])
        return ctx
    try:
        policy = load_policy(root)
        admission["runner_validation"] = runner_validation_mode(policy)
    except ESAAError as exc:
        if exc.code != "POLICY_INVALID":
            raise
        a.require("policy", "RUNTIME_POLICY.yaml", exc.code, operation="request_operator")
        admission.update(status="blocked", next_operation="request_operator")
        ctx.update(next_operation="request_operator", missing_inputs=[])
        return ctx
    if action == "claim":
        readiness = assess_readiness(task, policy)
        ctx["task_readiness"] = readiness
        if readiness["blocked"]:
            a.require("task_readiness", "task", readiness["code"], operation="task lint")
    if ctx["source"] != "event_store":
        a.require("task", "source", "TASK_NOT_FOUND", status="unknown", operation="inspect_plugin")
    try:
        validate_runner_id(runner, root, policy)
        a.require("runner", "policy", observed=runner)
    except ESAAError as exc:
        a.require("runner", "policy", exc.code, operation="select_runner")
    if is_blocked_by_max_attempts(
        events, tid, policy.get("attempt_limits", {}).get("max_attempts_per_task", 3)
    ):
        a.require("attempts", "history", "MAX_ATTEMPTS_EXCEEDED", operation="request_operator")
    if not chosen:
        a.require("actor", "task", "PRINCIPAL_UNBOUND", operation="inspect_assignment")
    elif signed:
        try:
            principal = resolve_principal(registry, chosen)
            a.require("principal", "registry", observed=principal["actor_id"])
            if action == "complete" and principal["principal_id"] != last_transition_principal(
                events, "claim", tid
            ):
                a.require("owner", "history", "LOCK_VIOLATION", operation="select_owner")
        except ESAAError as exc:
            a.require("actor", "registry", exc.code, operation="select_actor")
        if not authorization:
            a.require(
                "authorization",
                "identity",
                "ACTOR_AUTH_FAILED",
                status="needs_input",
                operation="request_authorization",
            )
    elif action == "complete" and chosen != task.get("assigned_to"):
        a.require("owner", "task", "LOCK_VIOLATION", operation="select_owner")
    if action == "review":
        admission.update(
            review_policy="signed" if signed else review_authorization_mode(policy),
            runner_separation=review_runner_separation_mode(policy),
        )
        try:
            ctx["review_evidence"] = review_context(root, tid, chosen or "")
        except ESAAError as exc:
            a.require("reviewer", "policy", exc.code, operation="select_reviewer")
        if candidate is None:
            a.require(
                "decision", "review", "INPUT_INVALID", status="needs_input", operation="evaluate_evidence"
            )
    intent = candidate
    if action == "claim" and candidate is None:
        intent = {"activity_event": {"action": "claim", "task_id": tid, "prior_status": "todo"}}
    event = intent.get("activity_event") if isinstance(intent, dict) else None
    if intent is not None and (
        not isinstance(event, dict) or event.get("task_id") != tid or event.get("action") != action
    ):
        a.require("candidate", "schema", "SCHEMA_INVALID", operation="correct_candidate")
        intent = None
    if action == "complete":
        _completion(a, ctx, task, policy, intent, root, events, chosen or "")
    if action == "review" and intent and isinstance(event, dict):
        if not event.get("decision"):
            a.require(
                "decision", "review", "INPUT_INVALID", status="needs_input", operation="evaluate_evidence"
            )
        if task.get("required_review_mode") and not event.get("review_mode"):
            a.require(
                "review_mode",
                "task",
                "REVIEW_MODE_REQUIRED",
                status="needs_input",
                operation="complete_review_input",
            )
    if intent is not None and chosen and a.status == "ready":
        try:
            from .service import ESAAService

            # Use a fresh policy cache. Dry-run validates the exact payload without consuming nonces.
            result = ESAAService(root).submit(
                deepcopy(intent), actor=chosen, authorization=authorization, dry_run=True
            )
            if result["status"] != "dry_run":
                a.require("intent", "history", "REQUEST_CONFLICT", operation="inspect_receipt")
            else:
                a.require("intent", "dry_run", observed="accepted")
                if signed:
                    a.require("authorization", "signature", observed="verified")
        except ESAAError as exc:
            a.require(
                "intent",
                "dry_run",
                exc.code,
                operation="request_authorization" if exc.code.startswith("ACTOR_") else "correct_candidate",
            )
    if contract_digest(root) != contract_hash:
        a.require("contract", "workspace", "STALE_STATE_HASH")
    if a.status == "ready" and intent and chosen:
        token = guard_token(root, run, contract_hash, chosen, intent)
        argv = [sys.executable, "-m", "esaa", "--root", str(root)]
        if runner != "unattended":
            argv += ["--runner", runner]
        argv += ["--if-context", token]
        if candidate is None:
            argv += ["claim", tid, "--actor", chosen]
        else:
            argv += ["submit", "-", "--actor", chosen]
            admission["stdin"] = "same_candidate_json"
        if signed:
            admission["authorization_input"] = "--authorization or ESAA_AUTHORIZATION"
        admission.update(argv=argv, context_token=token)
        ctx.update(next_command=shlex.join(argv), next_command_argv=argv, ready_to_submit=True)
    admission.update(status=a.status, next_operation=a.operation)
    ctx.update(next_operation=a.operation, missing_inputs=a.missing)
    return ctx
