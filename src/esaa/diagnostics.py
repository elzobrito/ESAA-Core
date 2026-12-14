"""Read-only prerequisite checks. No authorization or reservation is issued."""

import os
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any

from .claim_admission import claim_requirements
from .contract_diff import diagnose_contracts
from .errors import ESAAError
from .projection_check import compare_projections
from .projector import materialize
from .provenance import resolve_runner
from .recovery import recovery_hint
from .reject_codes import GOVERNANCE_FILES_MISSING
from .runtime_policy import load_policy, validate_runner_id
from .store_runtime import parse_event_store
from .task_readiness import assess
from .verification_config import current_config, validate_check_ids

Row = dict[str, Any]
READ, WRITE, RUN = "dispatch-context", "submit", "verification run"
REQUIRED_GOVERNANCE_FILES = (
    ".roadmap/AGENT_CONTRACT.yaml",
    ".roadmap/agent_result.schema.json",
)


def missing_governance_files(root: Path) -> list[str]:
    return [rel for rel in REQUIRED_GOVERNANCE_FILES if not (root / rel).is_file()]


def assert_governance_files(root: Path) -> None:
    missing = missing_governance_files(root)
    if missing:
        raise ESAAError(
            GOVERNANCE_FILES_MISSING,
            f"Missing governance contracts ({', '.join(missing)}). Run 'esaa bootstrap --profile public'.",
            penalizes_counter=False,
        )


def _probe(args: list[str], deadline: float, failure: str) -> str | None:
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        return "DOCKER_PROBE_TIMEOUT"
    try:
        result = subprocess.run(
            ["docker", *args],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=min(remaining, 3),
        )
    except subprocess.TimeoutExpired:
        return "DOCKER_PROBE_TIMEOUT"
    except OSError:
        return failure
    return failure if result.returncode else None


def diagnose(root: Path, caps: Row, task_id: str | None, actor: str | None, probe: bool) -> Row:
    findings: list[Row] = []
    runtime: Row = dict(daemon="not_checked", images={})
    dependencies: list[Row] = []

    def add(component: str, code: str, *operations: str, **details: Any) -> None:
        findings.append(dict(component=component, code=code, operations=list(operations), **details))

    directory = root / ".roadmap"
    events: list[Row] | None = None
    task = None
    missing_gov = missing_governance_files(root)
    if missing_gov:
        add("workspace", GOVERNANCE_FILES_MISSING, READ, WRITE, RUN, missing=missing_gov)
    elif caps["status"] == "blocked":
        add("workspace", caps["error_code"], READ, WRITE, RUN)
    else:
        try:
            events = parse_event_store(root)
            views = dict(
                zip(("roadmap.json", "issues.json", "lessons.json"), materialize(events), strict=True)
            )
            if compare_projections(root, views, ignore_updated_at=not events)["divergent"]:
                add("projections", "PROJECTION_DRIFT", READ, WRITE, RUN)
            if task_id is not None:
                tasks = {t["task_id"]: t for t in views["roadmap.json"]["tasks"]}
                task = tasks.get(task_id)
                if task is None:
                    add("task", "TASK_NOT_FOUND", READ, WRITE, RUN)
                elif task["status"] == "todo":
                    dependencies = claim_requirements({k: t["status"] for k, t in tasks.items()}, task)
                    for dep in dependencies:
                        if dep["code"]:
                            add(dep["key"], dep["code"], WRITE, task_id=dep["task_id"])
            policy = load_policy(root)
            if task and task["status"] == "todo":
                readiness = assess(task, policy)
                if readiness["blocked"]:
                    add("task_readiness", readiness["code"], WRITE)
            validate_runner_id(resolve_runner()["runner_id"], root, policy)
        except ESAAError as exc:
            if exc.code == "RUNNER_UNKNOWN":
                add("runner", exc.code, WRITE, RUN)
            else:
                add("workspace", exc.code, READ, WRITE, RUN)
        except (OSError, ValueError, KeyError, TypeError):
            add("workspace", "WORKSPACE_INVALID", READ, WRITE, RUN)
        if caps.get("error_code") and not any(f["code"] == caps["error_code"] for f in findings):
            add("authorization", caps["error_code"], WRITE)

    if not (os.access(directory, os.W_OK | os.X_OK) and os.access(directory / "activity.jsonl", os.W_OK)):
        add("store", "WRITE_PERMISSION", WRITE, RUN)

    images: dict[str, list[str]] = {}
    if events is not None:
        try:
            checks = current_config(events)["config"]["checks"]
            if task is not None:
                if task["status"] != "in_progress" or (actor and actor != task.get("assigned_to")):
                    add("owner", "LOCK_VIOLATION", RUN)
                ids = validate_check_ids(task.get("executable_checks", []), events)
                checks = [c for c in checks if c["id"] in ids]
            if not task_id or task:
                for check in checks:
                    images.setdefault(check["image"], []).append(check["id"])
        except ESAAError as exc:
            add("catalog", exc.code, RUN)
        except (KeyError, TypeError, ValueError):
            add("catalog", "VERIFICATION_CONFIG_INVALID", RUN)

    docker = bool(shutil.which("docker"))
    runtime["images"] = {image: "not_checked" for image in images}
    if not docker:
        add("docker", "DOCKER_MISSING", RUN)
    elif probe:
        deadline = time.monotonic() + 8
        error = _probe(["version", "--format", "{{.Server.Version}}"], deadline, "DOCKER_DAEMON_UNAVAILABLE")
        runtime["daemon"] = error or "available"
        if error:
            add("daemon", error, RUN)
        else:
            for image, ids in images.items():
                error = _probe(["image", "inspect", "--", image], deadline, "DOCKER_IMAGE_UNAVAILABLE")
                runtime["images"][image] = error or "available"
                if error:
                    add("image", error, RUN, checks=ids)
                    if error == "DOCKER_PROBE_TIMEOUT":
                        break

    if events is not None:
        seq = events[-1]["event_seq"] if events else 0
        try:
            if caps.get("last_event_seq", seq) != seq or (probe and events != parse_event_store(root)):
                add("snapshot", "STALE_STATE_HASH", READ, WRITE, RUN)
        except (ESAAError, OSError, ValueError):
            add("snapshot", "STALE_STATE_HASH", READ, WRITE, RUN)

    def operation_result(operation: str) -> Row:
        reasons = list(dict.fromkeys(f["code"] for f in findings if operation in f["operations"]))
        first = reasons[0] if reasons else None
        return dict(
            blocked=bool(first),
            reason=first,
            reasons=reasons,
            requires_operator=any(recovery_hint(code)["requires_human"] for code in reasons),
            status="blocked" if first else ("ready" if operation == READ else "conditional"),
            next_step=(
                ("inspect_projection" if first == "PROJECTION_DRIFT" else recovery_hint(first)["operation"])
                if first
                else ("probe_docker" if operation == RUN and not probe else "check_authorization")
            ),
        )

    operations = {key: operation_result(key) for key in (READ, WRITE, RUN)}
    return dict(
        status="blocked" if operations[WRITE]["blocked"] else "ok",
        capabilities=caps,
        contract_diff=diagnose_contracts(root),
        docker_installed=docker,
        docker=runtime,
        task_id=task_id,
        dependencies=dependencies,
        operations=operations,
        findings=findings,
    )
