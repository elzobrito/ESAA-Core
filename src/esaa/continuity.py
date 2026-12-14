"""Read-only restart from the authoritative history. No durable cursor or saved credentials."""

from __future__ import annotations

import hashlib
from copy import deepcopy
from pathlib import Path
from typing import Any

from .errors import ESAAError, recovery_hint
from .file_effects import assert_confined_destination, verify_artifact
from .projector import materialize
from .verification_candidate import cycle_id
from .verification_gate import validate_evidence
from .verification_results import find_result

Row = dict[str, Any]


def _effects(root: Path, history: list[Row]) -> list[Row]:
    latest = {}
    for event in history:
        if event["action"] == "orchestrator.file.write":
            for effect in event["payload"].get("effects", []):
                latest[effect["path"]] = effect
    rows = []
    for path, effect in latest.items():
        state = "unverified"
        try:
            if effect.get("effect_scope") != "external" and not Path(path).is_absolute():
                target = assert_confined_destination(root, path)
                if not target.exists():
                    state = "missing"
                elif target.is_file() and not target.is_symlink():
                    digest = hashlib.sha256()
                    with target.open("rb") as stream:
                        for chunk in iter(lambda: stream.read(65536), b""):
                            digest.update(chunk)
                    state = "applied" if digest.hexdigest() == effect["after_sha256"] else "changed"
            if effect.get("artifact_path") and not verify_artifact(root, effect["artifact_path"])[0]:
                state = "invalid_artifact"
        except (OSError, ESAAError, ValueError):
            state = "unverified"
        rows.append(dict(path=path, state=state, sha256=effect.get("after_sha256")))
    return rows


def _evidence(root: Path, events: list[Row], actor: str, candidate: Row, runs: list[Row]) -> str | None:
    # Never overwrite an explicit execution or mutate the caller's envelope.
    verification = candidate["activity_event"].get("verification", {})
    requested = verification.get("execution_id")
    ids = [requested] if requested else [r["execution_id"] for r in runs if r["status"] == "passed"]
    for run_id in ids:
        trial = deepcopy(candidate)
        trial.pop("request_id", None)
        trial["activity_event"]["verification"]["execution_id"] = run_id
        try:
            if validate_evidence(root, events, actor, trial) is not None:
                candidate["activity_event"].setdefault("verification", {})["execution_id"] = run_id
                return run_id
        except ESAAError as exc:
            if exc.code != "VERIFICATION_STALE":
                raise
            if requested:
                return None
    return None


def _checkpoint(
    root: Path, events: list[Row], task: Row, actor: str, candidate: Row | None, stale: bool
) -> Row:
    from .service import ESAAService

    tid = task["task_id"]
    history = [e for e in events if e["payload"].get("task_id") == tid]
    cycle = cycle_id(history, tid)
    current = [e for e in history if e["event_seq"] >= cycle]

    def last(*actions: str) -> Row | None:
        return next((e for e in reversed(history) if e["action"] in actions), None)

    transition = last("claim", "complete", "review", "task.release", "verification.run")
    review = last("review")
    delivered = last("complete")
    rejected = next((e for e in reversed(current) if e["action"] == "output.rejected"), None)
    runs = []
    for event in reversed(current):
        if event["action"] == "verification.run":
            run = find_result(root, events, event["payload"]["run_id"])
            runs.append(dict(execution_id=run["run_id"], status=run["status"]))
    effects = _effects(root, history)
    status = task["status"]
    row: Row = dict(
        task_id=tid,
        status=status,
        assigned_to=task.get("assigned_to"),
        cycle_seq=cycle,
        last_action=transition["action"] if transition else None,
        last_action_seq=transition["event_seq"] if transition else None,
        last_event_seq=history[-1]["event_seq"] if history else None,
        stale_claim=stale,
        recorded_runs=runs,
        candidate_verified=False,
        next_command_argv=None,
        next_operation=None,
        ready_to_submit=False,
        objective=task.get("description") or task["title"],
        outputs=task.get("outputs"),
        acceptance_criteria=task.get("acceptance_criteria", []),
        effects=effects,
    )
    if review:
        row["last_review"] = dict(
            seq=review["event_seq"],
            actor=review["actor"],
            decision=review["payload"]["decision"],
            notes=review["payload"].get("notes"),
        )
    if delivered:
        row["last_delivery"] = dict(
            seq=delivered["event_seq"],
            provenance=delivered.get("delivery"),
            verification=delivered["payload"].get("verification"),
            current_cycle=delivered["event_seq"] >= cycle,
        )
    if rejected:
        code = rejected["payload"]["error_code"]
        row["last_rejection"] = dict(seq=rejected["event_seq"], error_code=code, recovery=recovery_hint(code))
    if status == "done":
        return row
    if any(e["state"] != "applied" for e in effects) and status == "review":
        row["next_operation"] = "reconcile_effects"
        return row
    if status == "review":
        row["next_operation"] = "await_review"
        return row
    if transition and transition["action"] == "task.release":
        row.update(next_operation="inspect_release", release_reason=transition["payload"].get("reason"))
        return row
    if candidate is not None and task.get("executable_checks"):
        run_id = _evidence(root, events, actor, candidate, runs)
        if run_id:
            row.update(candidate_verified=True, execution_id=run_id)
    ctx = ESAAService(root).dispatch_context(tid, actor=actor, candidate=candidate)
    if ctx["last_event_seq"] != events[-1]["event_seq"]:
        raise ESAAError("STALE_STATE_SEQ", "Dispatch changed during resume")
    for key in (
        "admission",
        "next_operation",
        "next_command_argv",
        "ready_to_submit",
        "missing_inputs",
        "expected_action",
        "minimum_checks",
        "boundaries",
        "references",
        "task",
        "dep_interfaces",
        "issues",
        "lessons",
        "effective_limits",
        "schema_slice",
        "example_envelope",
        "example_executable",
    ):
        if key in ctx:
            row[key] = ctx[key]
    if row["candidate_verified"]:
        row["candidate_patch"] = {"/activity_event/verification/execution_id": row["execution_id"]}
    return row


def reconstruct(root: Path, events: list[Row], actor: str, task_id: str | None, candidate: Row | None) -> Row:
    from .execution import build_eligibility

    if candidate is not None:
        activity = candidate.get("activity_event") if isinstance(candidate, dict) else None
        if (
            not task_id
            or not isinstance(activity, dict)
            or activity.get("task_id") != task_id
            or activity.get("action") != "complete"
            or not isinstance(activity.get("verification", {}), dict)
        ):
            raise ESAAError("INPUT_INVALID", "Provide a complete candidate for the requested task")
    roadmap = materialize(events)[0]
    stale = {t["task_id"] for t in build_eligibility(root, events, roadmap)["stale_claims"]}
    rows = []
    for task in roadmap["tasks"]:
        if task_id is not None:
            if task["task_id"] != task_id:
                continue
        elif task["status"] not in ("in_progress", "review"):
            continue
        if task.get("assigned_to") != actor:
            if task_id and task["status"] in ("done", "in_progress") and candidate is None:
                # A reviewer can reconcile their own last decision without acquiring the owner's work.
                decision = next(
                    (
                        e
                        for e in reversed(events)
                        if e["payload"].get("task_id") == task_id
                        and e["action"] in ("claim", "review", "complete", "task.release")
                    ),
                    None,
                )
                if decision and decision["action"] == "review" and decision["actor"] == actor:
                    rows.append(
                        dict(
                            task_id=task_id,
                            status=task["status"],
                            role="reviewer",
                            last_action="review",
                            last_action_seq=decision["event_seq"],
                            decision=decision["payload"]["decision"],
                            ready_to_submit=False,
                            next_command_argv=None,
                            next_operation=None,
                        )
                    )
                continue
            if task_id is None or task["status"] != "todo":
                continue
            release = next(
                (
                    e
                    for e in reversed(events)
                    if e["action"] == "task.release" and e["payload"].get("task_id") == task_id
                ),
                None,
            )
            if release and release["payload"]["previous"].get("assigned_to") != actor:
                continue
            if candidate is not None and not release:
                raise ESAAError("MISSING_CLAIM", "Resume the claim before preparing completion")
        rows.append(_checkpoint(root, events, task, actor, deepcopy(candidate), task["task_id"] in stale))
    return dict(version=1, last_event_seq=events[-1]["event_seq"] if events else 0, tasks=rows)
