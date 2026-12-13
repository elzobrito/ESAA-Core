"""Workspace-local at-most-once execution for commands with non-atomic effects."""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

from .durable_io import atomic_write_bytes, sync_directory
from .errors import ESAAError
from .provenance import resolve_runner
from .reject_codes import REQUEST_CONFLICT, REQUEST_IN_DOUBT
from .utils import canonical_json_bytes, sha256_hex

# Existing event-backed commands retain their original receipt protocol.
EVENT_WRITES = {"claim", "submit", "complete", "review", "task create"}
RESERVED_WRITES = {
    "bootstrap",
    "init",
    "run",
    "actor bootstrap",
    "actor register",
    "actor bind-alias",
    "actor trust-import",
    "reject",
    "onboard",
    "verification enable",
    "verification run",
    "task release",
    "task amend",
    "task set-limits",
    "activity clear",
    "contract migrate",
    "contract revert",
    "contract set",
    "issue report",
    "issue resolve",
    "hotfix create",
    "process",
    "project",
    "chain init",
    "store repair",
    "input binary",
    "input commands register",
    "plugin new",
    "plugin install",
    "plugin update",
    "plugin remove",
    "roadmap activate",
    "roadmap pause",
    "roadmap resume",
    "roadmap deactivate",
    "effects recover",
    "runner metrics",
    "scenario hotfix",
    "lesson approve",
    "lesson reject",
    "snapshot",
    "replay",
}

Result = dict[str, Any]


def _unknown() -> ESAAError:
    return ESAAError(
        REQUEST_IN_DOUBT,
        "Request reserved without a valid final receipt. Inspect history and external effects before any new intent.",
        penalizes_counter=False,
    )


def _directory(root: Path) -> Path:
    directory = root
    for segment in (".roadmap", "write-requests"):
        directory = directory / segment
        if directory.is_symlink():
            raise _unknown()
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        sync_directory(directory.parent)
    return directory


def _replay(path: Path, digest: str) -> Result:
    if path.is_symlink() or not path.is_file():
        raise _unknown()
    try:
        record = json.loads(path.read_bytes())
        if not isinstance(record, dict) or record.pop("checksum", None) != sha256_hex(record):
            raise _unknown()
        if record["digest"] != digest:
            raise ESAAError(REQUEST_CONFLICT, "request_id already bound to another command or input")
        if record.get("state") != "finished" or not isinstance(record.get("receipt"), dict):
            raise _unknown()
        return dict(status="already_committed", events_appended=0, files_written=0, **record["receipt"])
    except (ValueError, KeyError, TypeError, OSError) as exc:
        raise _unknown() from exc


def _save(path: Path, record: Result) -> None:
    atomic_write_bytes(path, canonical_json_bytes(dict(record, checksum=sha256_hex(record))))


def execute_once(root: Path, command: str, key: str, intent: Result, execute: Callable[[], Result]) -> Result:
    """The atomic mkdir is the one-way fence. Never expire a live or uncertain execution."""
    if (
        command not in RESERVED_WRITES
        or not isinstance(key, str)
        or not re.fullmatch(r"[a-zA-Z0-9._:-]{1,128}", key)
    ):
        raise ESAAError("INVALID_ARGUMENT", "Invalid operation or request_id")
    scope = [resolve_runner()["runner_id"], intent.get("actor"), key]
    digest = sha256_hex([scope, command, intent])
    directory = _directory(root) / sha256_hex(scope)
    path = directory / "receipt.json"
    try:
        directory.mkdir(mode=0o700)
    except FileExistsError:
        if directory.is_symlink() or not directory.is_dir():
            raise _unknown() from None
        return _replay(path, digest)
    sync_directory(directory.parent)
    _save(path, dict(state="started", command=command, digest=digest))
    result = execute()
    # A receipt is a reference, never a copy of a candidate, credential or check log.
    summary = {
        field: result[field]
        for field in (
            "task_id",
            "issue_id",
            "run_id",
            "verify_status",
            "chain_status",
            "processed",
            "accepted",
            "rejected",
            "steps_executed",
        )
        if isinstance(result.get(field), (str, int))
    }
    summary.update(original_status=result.get("status"), original_last_event_seq=result.get("last_event_seq"))
    _save(path, dict(state="finished", command=command, digest=digest, receipt=summary))
    return result


SERVICE_WRITES = {
    "amend_task": "task amend",
    "set_task_limits": "task set-limits",
    "release_task": "task release",
    "report_issue": "issue report",
    "resolve_issue": "issue resolve",
    "create_hotfix": "hotfix create",
    "verification_enable": "verification enable",
    "verification_run": "verification run",
    "process": "process",
    "run": "run",
    "reject_output": "reject",
    "clear_activity": "activity clear",
    "init": "init",
    "project": "project",
    "replay": "replay",
    "onboard": "onboard",
    "recover_file_effects": "effects recover",
    "record_runner_metrics": "runner metrics",
    "bootstrap_actor_authority": "actor bootstrap",
    "register_actor": "actor register",
    "bind_actor_alias": "actor bind-alias",
    "import_owner_trust_pin": "actor trust-import",
}
