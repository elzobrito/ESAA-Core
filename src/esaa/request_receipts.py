"""Read committed intent receipts under the caller's request lock."""

from pathlib import Path
from typing import Any

from .errors import ESAAError
from .identity import authorize_agent_event
from .projector import materialize
from .provenance import resolve_runner
from .reject_codes import REQUEST_CONFLICT
from .runtime_policy import validate_runner_id
from .store_runtime import parse_event_store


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
