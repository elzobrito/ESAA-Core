"""Optimistic precondition for commands produced by dispatch-context."""

import hashlib
from pathlib import Path
from typing import Any

from .constants import PACKAGE_VERSION
from .errors import ESAAError
from .projector import materialize
from .provenance import resolve_runner
from .utils import sha256_hex


def contract_digest(root: Path) -> str:
    files = {}
    for name in (
        "AGENT_CONTRACT.yaml",
        "agent_result.schema.json",
        "RUNTIME_POLICY.yaml",
        "agents_swarm.yaml",
        "ORCHESTRATOR_CONTRACT.yaml",
    ):
        path = root / ".roadmap" / name
        try:
            files[name] = hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else None
        except OSError:
            if name != "RUNTIME_POLICY.yaml":
                raise
            # load_policy will report POLICY_INVALID, leaving diagnostic reads available.
            files[name] = "unreadable"
    return sha256_hex(files)


def guard_token(
    root: Path, run: dict[str, Any], contract_hash: str, actor: str, output: dict[str, Any]
) -> str:
    return sha256_hex(
        [
            PACKAGE_VERSION,
            str(root.resolve()),
            run["last_event_seq"],
            run["projection_hash_sha256"],
            contract_hash,
            resolve_runner()["runner_id"],
            actor,
            output,
        ]
    )


def check_context(root: Path, token: str, actor: str, output: dict[str, Any]) -> None:
    from .store_runtime import parse_event_store

    run = materialize(parse_event_store(root))[0]["meta"]["run"]
    if token != guard_token(root, run, contract_digest(root), actor, output):
        raise ESAAError(
            "STALE_STATE_HASH",
            "Dispatch context or intent changed. Run dispatch-context again.",
            penalizes_counter=False,
        )
