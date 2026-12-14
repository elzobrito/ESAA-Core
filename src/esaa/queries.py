"""Read-only task and event queries; never trust or rewrite cached projections."""

from __future__ import annotations

import base64
import json
from pathlib import Path
from typing import Any

from .errors import ESAAError
from .projector import materialize
from .seeds import tasks_with_planned_plugins
from .store_runtime import parse_event_store
from .utils import sha256_hex


def _events(root: Path) -> list[dict[str, Any]]:
    if not (root / ".roadmap/activity.jsonl").is_file():
        raise ESAAError("EVENT_STORE_MISSING", "workspace is not initialized; no files were created")
    return parse_event_store(root)


def _limit(value: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= 1000:
        raise ESAAError("INVALID_ARGUMENT", "limit must be between 1 and 1000")
    return value


def list_tasks(
    root: Path,
    *,
    statuses: list[str] | None = None,
    kind: str | None = None,
    assigned_to: str | None = None,
    source: str = "all",
    limit: int = 100,
    cursor: str | None = None,
) -> dict[str, Any]:
    _limit(limit)
    if source not in {"all", "event_store", "planned"}:
        raise ESAAError("INVALID_ARGUMENT", "invalid task source")
    if set(statuses or []) - {"todo", "in_progress", "review", "done"} or kind not in {
        None,
        "spec",
        "impl",
        "qa",
    }:
        raise ESAAError("INVALID_ARGUMENT", "invalid task status or kind")
    events = _events(root)
    roadmap, _, _ = materialize(events)
    tasks, sources = tasks_with_planned_plugins(root, roadmap["tasks"])
    seq = events[-1]["event_seq"] if events else 0
    filters = {
        "status": sorted(set(statuses or [])),
        "kind": kind,
        "assigned_to": assigned_to,
        "source": source,
    }
    fingerprint = sha256_hex({"tasks": tasks, "sources": sources, "seq": seq, "filters": filters})
    after = ""
    if cursor:
        try:
            token = json.loads(base64.urlsafe_b64decode(cursor.encode("ascii")))
            if (
                not isinstance(token, dict)
                or set(token) != {"fingerprint", "after"}
                or not isinstance(token["after"], str)
            ):
                raise ValueError("invalid shape")
        except (ValueError, UnicodeError, TypeError) as exc:
            raise ESAAError("INVALID_ARGUMENT", "invalid task cursor") from exc
        if token["fingerprint"] != fingerprint:
            raise ESAAError("QUERY_CURSOR_STALE", "task query changed; start again without cursor")
        after = token["after"]
    rows = [
        dict(task, source=sources[task["task_id"]])
        for task in sorted(tasks, key=lambda t: t["task_id"])
        if (not statuses or task["status"] in statuses)
        and (kind is None or task["task_kind"] == kind)
        and (assigned_to is None or task.get("assigned_to") == assigned_to)
        and (
            source == "all"
            or (source == "planned" and sources[task["task_id"]] != "event_store")
            or sources[task["task_id"]] == source
        )
    ]
    remaining = [row for row in rows if row["task_id"] > after]
    page = remaining[:limit]
    next_cursor = None
    if len(remaining) > limit:
        next_cursor = base64.urlsafe_b64encode(
            json.dumps({"fingerprint": fingerprint, "after": page[-1]["task_id"]}).encode()
        ).decode()
    return {
        "tasks": page,
        "total": len(rows),
        "filters": filters,
        "next_cursor": next_cursor,
        "last_event_seq": seq,
    }


def list_activity(
    root: Path,
    *,
    task_id: str | None = None,
    actions: list[str] | None = None,
    exclude_actions: list[str] | None = None,
    hide_verify: bool = False,
    after_seq: int = 0,
    limit: int = 100,
) -> dict[str, Any]:
    _limit(limit)
    if isinstance(after_seq, bool) or not isinstance(after_seq, int) or after_seq < 0:
        raise ESAAError("INVALID_ARGUMENT", "after-seq must be a non-negative integer")
    events = _events(root)
    rows = [
        event
        for event in events
        if event["event_seq"] > after_seq
        and (task_id is None or event["payload"].get("task_id") == task_id)
        and (not actions or event["action"] in actions)
        and event["action"] not in (exclude_actions or [])
        and not (hide_verify and event["action"].startswith("verify."))
    ]
    page = rows[:limit]
    return {
        "events": page,
        "filters": {
            "task_id": task_id,
            "actions": actions or [],
            "exclude_actions": exclude_actions or [],
            "hide_verify": hide_verify,
        },
        "next_after_seq": page[-1]["event_seq"] if page else after_seq,
        "has_more": len(rows) > limit,
        "last_event_seq": events[-1]["event_seq"] if events else 0,
    }


def format_query(result: dict[str, Any], output_format: str) -> str:
    rows = result.get("tasks", result.get("events", []))
    if output_format == "jsonl":
        return "\n".join(json.dumps(row, ensure_ascii=True) for row in rows)
    if output_format == "table":
        columns = (
            ["task_id", "status", "task_kind", "assigned_to", "source", "title"]
            if "tasks" in result
            else ["event_seq", "action", "actor", "task_id"]
        )

        def value(row, key):
            item = (
                row.get("payload", {}).get(key, "")
                if key == "task_id" and "payload" in row
                else row.get(key, "")
            )
            return "".join(c if c.isprintable() else " " for c in str(item))

        return "\n".join(
            ["\t".join(columns)] + ["\t".join(value(row, key) for key in columns) for row in rows]
        )
    return json.dumps(result, ensure_ascii=True, indent=2)


def resume(root: Path, actor: str, task_id: str | None = None, candidate: Any = None) -> dict[str, Any]:
    from .continuity import reconstruct

    events = _events(root)
    result = reconstruct(root, events, actor, task_id, candidate)
    if result["tasks"] and _events(root) != events:
        raise ESAAError("STALE_STATE_SEQ", "History changed during resume. Repeat the read.")
    return result


def review_context(root: Path, task_id: str, actor: str) -> dict[str, Any]:
    from .dispatch import filter_issues
    from .identity import last_transition_principal, project_registry, resolve_principal
    from .provenance import resolve_runner
    from .review_evidence import delivery_integrity, evidence_map
    from .runtime_policy import (
        assert_review_runner_separation,
        load_policy,
        resolve_role,
        review_authorization_mode,
        review_runner_separation_mode,
    )
    from .store import load_agent_contract, require_task
    from .verification_candidate import cycle_id
    from .verification_results import find_result

    events = _events(root)
    roadmap, issues, _ = materialize(events)
    task = require_task(roadmap, task_id)
    if task["status"] != "review":
        raise ESAAError("PRIOR_STATUS_MISMATCH", "review context requires review status")
    policy = load_policy(root)
    mode = review_authorization_mode(policy)
    registry = project_registry(events)
    separation = review_runner_separation_mode(policy)
    if registry["active"]:
        mode = "signed"
        principal = resolve_principal(registry, actor)
        permitted = (
            principal["role"] == "qa"
            and "review" in principal["authorization_scope"]
            and principal["principal_id"]
            not in {last_transition_principal(events, op, task_id) for op in ("claim", "complete")}
        )
    elif mode == "qa_role":
        permitted = resolve_role(actor, root=root) in {"qa", "orchestrator"}
        if separation == "enforce":
            assert_review_runner_separation(events, task_id, resolve_runner()["runner_id"])
    else:
        permitted = actor == task.get("assigned_to")
    if not permitted:
        raise ESAAError("REVIEW_ROLE_VIOLATION", "actor cannot review this task")
    history = [e for e in events if e["payload"].get("task_id") == task_id]
    completed = next(e for e in reversed(history) if e["action"] == "complete")
    outputs = task["outputs"]["files"]
    effects = [
        effect
        for event in history
        if event["action"] == "orchestrator.file.write" and event["event_seq"] > completed["event_seq"]
        for effect in event["payload"]["effects"]
    ]
    integrity = delivery_integrity(root, completed, effects, outputs)
    files = [row for row in integrity["outputs"] if row["has_effect"]]
    declared = completed["payload"].get("verification", {})
    execution = None
    if run := declared.get("execution_id"):
        try:
            result = find_result(root, events, run)
            if (
                result["task_id"] != task_id
                or result["status"] != "passed"
                or not task.get("executable_checks")
                or sorted(result["binding"]["checks"]) != sorted(task["executable_checks"])
                or result["binding"]["task_id"] != task_id
                or result["binding"]["actor"] != completed["actor"]
                or result["binding"]["cycle"] != cycle_id(history, task_id)
            ):
                raise ESAAError("VERIFICATION_FAILED", "unbound evidence")
            execution = dict(run_id=run, status="passed_at_completion", checks=result["binding"]["checks"])
        except ESAAError as exc:
            execution = dict(run_id=run, error=exc.code)
    return dict(
        task_id=task_id,
        objective=task["description"],
        review_mode=task.get("required_review_mode"),
        last_event_seq=events[-1]["event_seq"],
        policy=mode,
        qa_self_review=policy.get("qa_self_review", "warn"),
        self_review=bool(actor in {str(task.get("assigned_to") or ""), str(completed.get("actor") or "")}),
        runner_separation=separation,
        signature_required=registry["active"],
        independence_proven=False,
        scope=load_agent_contract(root)["boundaries"]["by_task_kind"][task["task_kind"]],
        scope_patch=task.get("scope_patch", []),
        grants=task.get("boundary_grant", []),
        issues=filter_issues(issues["issues"], task),
        declared=declared,
        observed=files,
        delivery=integrity,
        executed=execution,
        missing_outputs=sorted(set(outputs) - {f["path"] for f in files}),
        **evidence_map(task, declared, files, execution),
        decision_required=True,
    )
