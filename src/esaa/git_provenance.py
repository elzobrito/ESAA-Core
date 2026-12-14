"""Capture the pre-effect working tree, never infer a delivery commit."""

from __future__ import annotations

import hashlib
import os
import re
import subprocess
from pathlib import Path
from typing import Any

from .errors import ESAAError
from .file_effects import assert_confined_destination

Row = dict[str, Any]


def git_observation(root: Path) -> Row:
    unknown = dict(base_commit=None, dirty=None)
    if not (root / ".git").exists():
        return dict(unknown, status="no_repository")
    env = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "ESAA_"))}
    env.update(GIT_OPTIONAL_LOCKS="0", GIT_NO_LAZY_FETCH="1", GIT_TERMINAL_PROMPT="0", GIT_ALLOW_PROTOCOL="")
    try:
        proc = subprocess.run(
            [
                "git",
                "-c",
                "core.fsmonitor=false",
                "status",
                "--porcelain=v2",
                "--branch",
                "--no-ahead-behind",
                "--untracked-files=normal",
                "--ignore-submodules=all",
                "-z",
            ],
            cwd=root,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            stdin=subprocess.DEVNULL,
            timeout=3,
            check=True,
        )
    except (OSError, subprocess.SubprocessError):
        return dict(unknown, status="unavailable")
    records = proc.stdout.split(b"\0")
    oid = next((r[13:] for r in records if r.startswith(b"# branch.oid ")), b"")
    dirty = any(r and not r.startswith(b"# ") for r in records)
    if oid == b"(initial)":
        return dict(status="unborn", dirty=dirty, base_commit=None)
    if not re.fullmatch(rb"[0-9a-f]{40}(?:[0-9a-f]{24})?", oid):
        return dict(unknown, status="unavailable")
    return dict(status="observed", dirty=dirty, base_commit=oid.decode("ascii"))


def checkout_digest(root: Path, path: str) -> Row:
    parts = path.replace("\\", "/").split("/")
    if any(s.lower() in ("..", ".git", ".roadmap") for s in parts) or ":" in path or Path(path).is_absolute():
        return dict(status="unavailable", sha256=None)
    try:
        file = assert_confined_destination(root, path)
        if file.is_symlink() or (file.exists() and not file.is_file()):
            return dict(status="unavailable", sha256=None)
        with file.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        return dict(status="observed", sha256=digest)
    except FileNotFoundError:
        return dict(status="missing", sha256=None)
    except (OSError, ValueError, RuntimeError, ESAAError):
        return dict(status="unavailable", sha256=None)


def attach_delivery(
    root: Path,
    event: Row,
    task: Row,
    effects: list[Row],
    *,
    policy: Row | None = None,
    scope_warnings: list[str] | None = None,
) -> None:
    if event["action"] != "complete":
        return
    if scope_warnings is None and policy is not None and effects:
        from .runtime_policy import task_write_scope_mode
        from .validator import find_task_scope_violations

        if task_write_scope_mode(policy) == "advisory":
            scope_warnings = find_task_scope_violations(effects, task)
    outputs = {
        entry["path"]: dict(
            path=entry["path"], source="effect", sha256=entry["after_sha256"], status="planned"
        )
        for entry in effects
    }
    for path in task.get("outputs", {}).get("files", []):
        if path not in outputs:
            outputs[path] = dict(path=path, source="no_effect", **checkout_digest(root, path))
    delivery: Row = dict(version=1, git=git_observation(root), outputs=list(outputs.values()))
    if scope_warnings:
        delivery["scope_warnings"] = list(scope_warnings)
    event["delivery"] = delivery
