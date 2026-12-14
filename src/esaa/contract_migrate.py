"""Selective, additive migration of active agent and roadmap schemas."""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator, SchemaError

from .contract_diff import compare, load_contracts
from .errors import ESAAError

MIGRATABLE_SCHEMAS = ("agent_result.schema.json", "roadmap.schema.json")
PROTECTED_RELATIVE_PATHS = (
    ".roadmap/activity.jsonl",
    ".roadmap/roadmap.json",
    ".roadmap/issues.json",
    ".roadmap/lessons.json",
    ".roadmap/project_profile.json",
)


def _load_json(path: Path) -> dict[str, Any]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ESAAError("CONTRACT_MIGRATE_INVALID", f"unreadable schema: {path.name}") from exc
    if not isinstance(payload, dict):
        raise ESAAError("CONTRACT_MIGRATE_INVALID", f"schema must be an object: {path.name}")
    return payload


def _dump_json(payload: dict[str, Any]) -> str:
    return json.dumps(payload, ensure_ascii=False, indent=2) + "\n"


def _write_atomic(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix=".esaa-schema-", suffix=".tmp", dir=path.parent)
    temporary = Path(name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def _digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _backup_root(root: Path) -> Path:
    folder = root / ".roadmap"
    for part in ("backups", "contracts"):
        folder = folder / part
        if folder.is_symlink():
            raise ESAAError("CONTRACT_MIGRATE_INVALID", "Backup directory cannot be a symlink")
    return folder


def _apply(root: Path, pairs: dict[str, tuple[bytes, bytes]], source: str, emit: bool) -> None:
    """Compare before replacement, and never compensate a committed append."""
    folder = root / ".roadmap"
    log = folder / "activity.jsonl"
    changed = []
    prior_size = None

    def install(_: Any) -> None:
        nonlocal prior_size
        prior_size = log.stat().st_size if log.exists() else 0
        for name, (before, after) in pairs.items():
            dest = folder / name
            if dest.is_symlink() or dest.read_bytes() != before:
                raise ESAAError("CONTRACT_MIGRATE_CONFLICT", "Active schema changed during planning")
            if name == "roadmap.schema.json" and (folder / "roadmap.json").exists():
                if not Draft202012Validator(json.loads(after)).is_valid(_load_json(folder / "roadmap.json")):
                    raise ESAAError("CONTRACT_MIGRATE_CONFLICT", "Current tasks require the active schema")
            _write_atomic(dest, after.decode())
            changed.append(name)
            if dest.read_bytes() != after:
                raise ESAAError("CONTRACT_MIGRATE_INVALID", "Schema write verification failed")

    try:
        if emit and log.exists():
            inputs: list[tuple[str, str, str | None]] = [
                (name, _digest(after), _digest(before)) for name, (before, after) in pairs.items()
            ]
            _emit_contract_set_events(root, inputs, source=source, precommit=install)
        else:
            install(None)
    except Exception as exc:
        if changed and log.exists() and log.stat().st_size != prior_size:
            raise ESAAError(
                "REQUEST_IN_DOUBT", "Inspect contract.set and schema hashes before retry"
            ) from exc
        try:
            for name in reversed(changed):
                before, after = pairs[name]
                dest = folder / name
                if dest.read_bytes() != after:
                    raise OSError("Concurrent schema change")
                _write_atomic(dest, before.decode())
        except OSError as rollback:
            raise ESAAError("REQUEST_IN_DOUBT", "Inspect backup and schemas before retry") from rollback
        if isinstance(exc, OSError):
            raise ESAAError("CONTRACT_MIGRATE_INVALID", "Schema update failed and was rolled back") from exc
        raise


def migrate_active_contracts(
    root: Path, *, dry_run: bool = False, emit_events: bool = False
) -> dict[str, Any]:
    """Patch active schemas in place. Idempotent when the required arms already exist."""
    root = Path(root)
    roadmap_dir = root / ".roadmap"
    if not roadmap_dir.is_dir():
        raise ESAAError("ROADMAP_DIR_MISSING", f".roadmap not found under {root}")

    planned: list[dict[str, Any]] = []
    unchanged: list[str] = []
    patched_docs: list[tuple[str, Path, dict[str, Any], str]] = []

    active = load_contracts(root)
    diff, candidates = compare(active)
    if not diff["safe_to_apply"]:
        raise ESAAError(
            "CONTRACT_MIGRATE_CONFLICT",
            "Inspect incompatible contract fields: " + ", ".join(diff["fields"]["incompatible"]),
        )
    for name, schema in candidates.items():
        path = roadmap_dir / name
        if schema == active[name]:
            unchanged.append(f".roadmap/{name}")
            continue
        original_text = path.read_bytes().decode("utf-8")
        if json.loads(original_text) != active[name] or path.is_symlink():
            raise ESAAError("CONTRACT_MIGRATE_CONFLICT", "Schema changed during planning")
        Draft202012Validator.check_schema(schema)
        roadmap = roadmap_dir / "roadmap.json"
        if name == "roadmap.schema.json" and roadmap.exists():
            if not Draft202012Validator(schema).is_valid(_load_json(roadmap)):
                raise ESAAError(
                    "CONTRACT_MIGRATE_CONFLICT", "Existing roadmap does not satisfy proposed schema"
                )
        new_text = _dump_json(schema)
        planned.append(
            {
                "path": f".roadmap/{name}",
                "before_sha256": hashlib.sha256(original_text.encode("utf-8")).hexdigest(),
                "after_sha256": hashlib.sha256(new_text.encode("utf-8")).hexdigest(),
            }
        )
        patched_docs.append((name, path, schema, original_text))

    result: dict[str, Any] = {
        "status": "dry_run" if dry_run else "migrated" if planned else "unchanged",
        "applied": bool(planned) and not dry_run,
        "migration_required": bool(planned),
        "fields": diff["fields"],
        "files_planned": [item["path"] for item in planned],
        "dry_run": dry_run,
        "files_changed": [] if dry_run else [item["path"] for item in planned],
        "files_unchanged": unchanged,
        "protected_paths": list(PROTECTED_RELATIVE_PATHS),
        "changes": planned,
        "contract_diff": diff,
    }
    if dry_run or not planned:
        return result

    pairs = {
        name: (original.encode(), _dump_json(schema).encode()) for name, _, schema, original in patched_docs
    }
    manifest = _dump_json({name: [_digest(a), _digest(b)] for name, (a, b) in pairs.items()})
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
    backup = _backup_root(root) / (stamp + "-" + _digest(manifest.encode()))
    backup.mkdir(parents=True, mode=0o700)
    for name, (before, _) in pairs.items():
        (backup / name).write_bytes(before)
    (backup / "manifest.json").write_bytes(manifest.encode())
    _apply(root, pairs, "contract.migrate", emit_events)
    result["backup_dir"] = str(backup.relative_to(root)).replace("\\", "/")
    return result


def _emit_contract_set_events(
    root: Path,
    items: list[tuple[str, str, str | None]],
    *,
    source: str,
    dry_run: bool = False,
    precommit: Any = None,
) -> dict[str, Any]:
    from .events import make_event
    from .orchestrator_commit import commit_orchestrator_events
    from .store_runtime import append_transactional, next_event_seq, parse_event_store

    if not items:
        return {"events_appended": 0}
    events = parse_event_store(root)
    seq = next_event_seq(events)
    candidates = [
        make_event(
            seq + idx,
            "orchestrator",
            "contract.set",
            {
                "contract": name,
                "sha256": sha,
                "path": f".roadmap/{name}",
                "source": source,
                "previous_sha256": prev_sha,
            },
        )
        for idx, (name, sha, prev_sha) in enumerate(items)
    ]
    return commit_orchestrator_events(
        root, candidates, append_transactional, dry_run=dry_run, precommit=precommit
    )


def record_contract_set(
    root: Path,
    contracts: list[str] | None = None,
    *,
    source: str = "manual",
    dry_run: bool = False,
) -> dict[str, Any]:
    """Emit contract.set events for active contract files under .roadmap/."""
    root = Path(root)
    roadmap_dir = root / ".roadmap"
    default_names = [
        "AGENT_CONTRACT.yaml",
        "RUNTIME_POLICY.yaml",
        "agents_swarm.yaml",
        "agent_result.schema.json",
        "roadmap.schema.json",
    ]
    names = contracts or [name for name in default_names if (roadmap_dir / name).is_file()]
    if not names:
        raise ESAAError("CONTRACT_MIGRATE_INVALID", "no active contract files found in .roadmap/")
    items: list[tuple[str, str, str | None]] = []
    recorded: list[dict[str, str]] = []
    for name in names:
        path = roadmap_dir / name
        if not path.is_file():
            raise ESAAError("CONTRACT_MIGRATE_INVALID", f"contract file not found: .roadmap/{name}")
        sha = hashlib.sha256(path.read_bytes()).hexdigest()
        items.append((name, sha, None))
        recorded.append({"contract": name, "path": f".roadmap/{name}", "sha256": sha})
    commit = _emit_contract_set_events(root, items, source=source, dry_run=dry_run)
    return {
        "status": "dry_run" if dry_run else "recorded",
        "dry_run": dry_run,
        "contracts": recorded,
        "events_appended": commit.get("would_append_events", commit.get("events_appended", 0)),
    }


def check_contract_drift(root: Path) -> dict[str, Any]:
    """Compare recorded contract.set hashes against active .roadmap/ contract files."""
    from .projector import project_contracts
    from .store_runtime import parse_event_store

    root = Path(root)
    events = parse_event_store(root)
    recorded = project_contracts(events)
    if not recorded:
        return {"contract_status": "unrecorded", "divergent_contracts": []}
    divergent: list[dict[str, Any]] = []
    for name, info in sorted(recorded.items()):
        path = root / ".roadmap" / name
        actual = hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None
        if actual != info["sha256"]:
            divergent.append(
                {
                    "contract": name,
                    "expected_sha256": info["sha256"],
                    "actual_sha256": actual,
                }
            )
    return {
        "contract_status": "divergent" if divergent else "ok",
        "divergent_contracts": divergent,
    }


def revert_active_contracts(
    root: Path, backup_dir: str, *, dry_run: bool = False, emit_events: bool = False
) -> dict[str, Any]:
    """Restore allowlisted schemas from a migrate backup directory."""
    root = Path(root)
    source = Path(backup_dir)
    if not source.is_absolute():
        source = root / source
    if source.is_symlink() or not source.is_dir() or source.resolve().parent != _backup_root(root).resolve():
        raise ESAAError("CONTRACT_MIGRATE_INVALID", "Expected a workspace contract backup directory")
    manifest = source / "manifest.json"
    if (
        not manifest.is_file()
        or manifest.is_symlink()
        or not source.name.endswith("-" + _digest(manifest.read_bytes()))
    ):
        raise ESAAError(
            "CONTRACT_MIGRATE_INVALID", "Unverified or legacy backup. Inspect hashes before manual recovery"
        )
    hashes = _load_json(manifest)
    if not hashes or set(hashes) - set(MIGRATABLE_SCHEMAS):
        raise ESAAError("CONTRACT_MIGRATE_INVALID", "Invalid backup inventory")
    pairs = {}
    for name, expected in hashes.items():
        src = source / name
        dest = root / ".roadmap" / name
        if not src.is_file() or src.is_symlink() or not dest.is_file() or dest.is_symlink():
            raise ESAAError("CONTRACT_MIGRATE_INVALID", "Missing or unsafe schema")
        before = dest.read_bytes()
        original = src.read_bytes()
        if not isinstance(expected, list) or len(expected) != 2 or _digest(original) != expected[0]:
            raise ESAAError("CONTRACT_MIGRATE_INVALID", "Modified schema backup")
        if original == before:
            continue
        if _digest(before) != expected[1]:
            raise ESAAError("CONTRACT_MIGRATE_CONFLICT", "Schema modified after migration")
        try:
            schema = json.loads(original)
            Draft202012Validator.check_schema(schema)
        except (ValueError, SchemaError) as exc:
            raise ESAAError("CONTRACT_MIGRATE_INVALID", "Invalid backed up schema") from exc
        if name == "roadmap.schema.json" and (dest.parent / "roadmap.json").exists():
            if not Draft202012Validator(schema).is_valid(_load_json(dest.parent / "roadmap.json")):
                raise ESAAError("CONTRACT_MIGRATE_CONFLICT", "Revert would invalidate current tasks")
        pairs[name] = (before, original)
    planned = [f".roadmap/{name}" for name in pairs]
    if pairs and not dry_run:
        _apply(root, pairs, "contract.revert", emit_events)
    return {
        "status": "dry_run" if dry_run else "reverted" if pairs else "unchanged",
        "applied": bool(pairs) and not dry_run,
        "dry_run": dry_run,
        "files_planned": planned,
        "files_changed": [] if dry_run else planned,
        "from": str(source),
    }
