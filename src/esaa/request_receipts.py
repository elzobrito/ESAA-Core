"""Read committed intent receipts under the caller's request lock."""

import re
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from .errors import ESAAError
from .identity import authorize_agent_event
from .projector import materialize
from .provenance import resolve_runner
from .reject_codes import REQUEST_CONFLICT
from .runtime_policy import validate_runner_id
from .store_runtime import parse_event_store
from .utils import sha256_hex


def find_receipt(
    root: Path,
    actor: str,
    key: str,
    digest: str,
    output: dict[str, Any],
    authorization: dict[str, Any] | None,
    policy: dict[str, Any],
) -> dict[str, Any] | None:
    events = parse_event_store(root)
    for event in events:
        payload = event.get("payload", {})
        if event.get("actor") != actor or payload.get("_request_id") != key:
            continue
        validate_runner_id(resolve_runner()["runner_id"], root=root, policy=policy)
        task_id = payload["task_id"]
        task = next(t for t in materialize(events)[0]["tasks"] if t["task_id"] == task_id)
        # A signed workspace still requires a currently valid fresh authorization.
        extras = authorize_agent_event(
            root=root,
            events=events,
            actor=actor,
            task=task,
            action=event["action"],
            decision=payload.get("decision", ""),
            authorization=authorization,
            policy=policy,
        )
        if extras.get("_principal_id") != payload.get("_principal_id"):
            raise ESAAError("ACTOR_AUTH_FAILED", "request principal changed")
        if payload["_request_digest"] != digest:
            raise ESAAError(REQUEST_CONFLICT, "request_id already bound to different content")
        return dict(
            status="already_committed",
            task_id=task_id,
            action=event["action"],
            original_event_seq=event["event_seq"],
            original_event_id=event["event_id"],
            events_appended=0,
            files_written=0,
            effects_status="inspect" if "file_updates" in output else "none",
        )
    return None


def keyed(output: dict[str, Any], key: str | None) -> dict[str, Any]:
    if key is None:
        return output
    if "request_id" in output and output["request_id"] != key:
        raise ESAAError(REQUEST_CONFLICT, "CLI and envelope request_id differ")
    return {**output, "request_id": key}


@contextmanager
def request_lock(root: Path, key: str | None, dry_run: bool) -> Iterator[None]:
    from .store import _acquire_store_lock, _release_store_lock

    if key is not None and (not isinstance(key, str) or not re.fullmatch(r"[a-zA-Z0-9._:-]{1,128}", key)):
        raise ESAAError("SCHEMA_INVALID", "invalid request_id")
    lock = None if dry_run or key is None else _acquire_store_lock(root / ".roadmap" / "request")
    try:
        yield
    finally:
        if lock is not None:
            _release_store_lock(lock)


def creation_receipt(
    events: list[dict[str, Any]], key: str | None, intent: dict[str, Any], checks: list[str] | None
) -> tuple[dict[str, Any] | None, dict[str, str]]:
    """Operator namespace is per runner, independent of actor-scoped submissions."""
    if key is None:
        return None, {}
    runner = resolve_runner()["runner_id"]
    digest = sha256_hex([intent, checks])
    for event in events:
        payload = event["payload"]
        if (
            event["action"] != "task.create"
            or payload.get("_create_request_id") != key
            or event.get("runner", {}).get("runner_id") != runner
        ):
            continue
        if payload.get("_create_request_digest") != digest:
            raise ESAAError(REQUEST_CONFLICT, "request_id already bound to different content")
        return (
            dict(
                status="already_committed",
                task_id=payload["task_id"],
                action=event["action"],
                original_event_seq=event["event_seq"],
                original_event_id=event["event_id"],
                events_appended=0,
                files_written=0,
                effects_status="none",
            ),
            {},
        )
    return None, dict(_create_request_id=key, _create_request_digest=digest)


def admit_claim(
    admit: Callable[[str], dict[str, Any] | None], output: dict[str, Any]
) -> dict[str, Any] | None:
    """Admission itself writes, so defer it until after checking the receipt."""
    event = output.get("activity_event")
    if isinstance(event, dict) and event.get("action") == "claim" and isinstance(event.get("task_id"), str):
        return admit(event["task_id"])
    return None


def with_admission(result: dict[str, Any], admission: dict[str, Any] | None) -> dict[str, Any]:
    if admission:
        result["admission"] = dict(
            action="task.create", task_id=result["task_id"], events_appended=admission["events_appended"]
        )
        result["events_appended_total"] = result["events_appended"] + admission["events_appended"]
    return result


def split_request(agent_output: dict[str, Any]) -> tuple[dict[str, Any], str, str]:
    from copy import deepcopy

    output = deepcopy(agent_output)
    key = output.pop("request_id")
    if not isinstance(key, str):
        raise ESAAError("SCHEMA_INVALID", "invalid request_id")
    return output, key, sha256_hex(output)
