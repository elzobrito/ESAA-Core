from __future__ import annotations

import json
from copy import deepcopy
from pathlib import Path
from typing import TYPE_CHECKING, Any

from .claim_admission import assert_claim_admissible
from .conflicts import conflict_between_sets, explain_conflict, normalize_write_set
from .context_guard import check_context
from .edits import resolve_edit_updates
from .errors import ESAAError
from .events import build_hotfix_event, build_issue_resolve_event, make_event
from .external_effects import resolve_external_file_updates
from .file_effects import (
    commit_file_plan,
    commit_staged,
    compute_file_metadata,
    plan_file_updates,
)
from .git_provenance import attach_delivery
from .limit_revalidation import _revalidate_limits_under_lock as _revalidate_limits_under_lock
from .projector import apply_events, materialize, projection_summary, state_tasks
from .provenance import resolve_runner
from .runtime_policy import is_blocked_by_max_attempts, load_policy, validate_runner_id
from .seeds import all_tasks_done
from .snapshot import load_verified_replay
from .store_runtime import (
    load_agent_contract,
    load_agent_result_schema,
    next_event_seq,
    parse_event_store,
)
from .submission_rejections import record_submission_rejection, revalidate_submission
from .task_readiness import assert_task_ready
from .utils import normalize_rel_path
from .validator import (
    validate_agent_output,
    validate_file_update_resource_limits,
    validate_resolved_file_boundaries,
    validate_unique_file_update_paths,
)
from .verification_gate import validate_evidence

if TYPE_CHECKING:
    from .adapters.base import AgentAdapter


def _normalize_file_updates(root: Path, file_updates: list[dict[str, Any]]) -> list[dict[str, Any]]:
    normalized = [
        {**item, "path": normalize_rel_path(item["path"])}
        for item in resolve_edit_updates(root, file_updates)
    ]
    validate_unique_file_update_paths(normalized)
    return normalized


def _dry_run_file_effects(
    root: Path, file_updates: list[dict[str, Any]], task_id: str | None = None
) -> list[dict[str, Any]]:
    effects: list[dict[str, Any]] = []
    for item in file_updates:
        if "binary" in item:
            from .binary_dry_run import dry_run_binary

            effects.append(dry_run_binary(root, item, task_id))
            continue
        extra = {
            "effect_scope": item.get("_esaa_effect_scope", "workspace"),
            "source_path": item.get("_esaa_source_path", item["path"]),
            "target": item.get("_esaa_target"),
            "target_root": item.get("_esaa_target_root"),
            "target_path": item.get("_esaa_target_path"),
        }
        meta = compute_file_metadata(
            root,
            item["path"],
            item["content"],
            final_abs_path=item.get("_esaa_final_abs_path"),
            extra=extra,
        )
        meta["artifact_sha256"] = None
        meta["artifact_path"] = None
        effects.append(meta)
    return effects


def _file_write_payload(task_id: str, effects: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "task_id": task_id,
        "files": [effect["path"] for effect in effects],
        "effects": effects,
    }


class SubmissionMixin:
    if TYPE_CHECKING:
        root: Path
        adapter: AgentAdapter

        def _policy(self) -> dict[str, Any]: ...
        def _admit_planned_task_if_needed(self, task_id: str) -> dict[str, Any] | None: ...
        def task_state(self, task_id: str) -> dict[str, Any]: ...
        def _append_events_transactionally(
            self,
            base_events: list[dict[str, Any]],
            new_events: list[dict[str, Any]],
            precommit: Any = None,
            postcommit: Any = None,
            base_hash: str | None = None,
            result_task_id: str | None = None,
            planned_effects: dict[str, Any] | list[dict[str, Any]] | None = None,
        ) -> dict[str, Any]: ...

    def _submit_command(
        self,
        output: dict[str, Any],
        actor: str,
        task_id: str,
        dry_run: bool,
        authorization: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        return self.submit(
            output, actor=actor, dry_run=dry_run, authorization=authorization, include_task=not dry_run
        )

    def submit(
        self,
        agent_output: dict[str, Any],
        actor: str,
        dry_run: bool = False,
        authorization: dict[str, Any] | None = None,
        *,
        include_task: bool = False,
        if_context: str | None = None,
        request_id: str | None = None,
    ) -> dict[str, Any]:
        if if_context is not None:
            original = deepcopy(agent_output)

            from functools import partial

            guard = partial(check_context, self.root, if_context, actor, original)
        else:
            guard = None
        from . import request_receipts as receipts

        agent_output = receipts.keyed(agent_output, request_id)
        if "request_id" not in agent_output:
            if guard:
                guard()
            return self._submit_once(agent_output, actor, dry_run, authorization, include_task, guard=guard)
        output, key, digest = receipts.split_request(agent_output)
        with receipts.request_lock(self.root, key, dry_run):
            receipt = receipts.find_receipt(
                self.root, actor, key, digest, output, authorization, self._policy()
            )
            if receipt is not None:
                return receipt
            if guard:
                guard()
            admission = (
                receipts.admit_claim(self._admit_planned_task_if_needed, output)
                if include_task and not dry_run and not guard
                else None
            )
            result = self._submit_once(
                output, actor, dry_run, authorization, include_task, key, digest, guard
            )
            return receipts.with_admission(result, admission)

    def _submit_once(
        self,
        agent_output: dict[str, Any],
        actor: str,
        dry_run: bool,
        authorization: dict[str, Any] | None,
        include_task: bool,
        request_id: str | None = None,
        digest: str | None = None,
        guard: Any = None,
    ) -> dict[str, Any]:
        replay = load_verified_replay(self.root)
        events = replay.effective_events
        contract = load_agent_contract(self.root)
        schema = load_agent_result_schema(self.root)
        # AUD-O1-010: reutiliza estado verificado (snapshot + tail) sem replay completo.
        state = replay.state
        base_hash = projection_summary(state)["projection_hash_sha256"]
        known_tasks = state_tasks(state)
        activity_event = agent_output.get("activity_event", {})
        task_id = activity_event.get("task_id")
        if not task_id:
            raise ESAAError("SCHEMA_INVALID", "activity_event.task_id is required")
        task = next((deepcopy(t) for t in known_tasks if t["task_id"] == task_id), None)
        if not task:
            raise ESAAError("TASK_NOT_FOUND", f"task_id not found: {task_id}")
        # R2: bloqueia se ja atingiu max_attempts
        policy = load_policy(self.root) if activity_event.get("action") == "claim" else self._policy()
        max_attempts = policy.get("attempt_limits", {}).get("max_attempts_per_task", 3)
        if is_blocked_by_max_attempts(events, task_id, max_attempts):
            raise ESAAError(
                "MAX_ATTEMPTS_EXCEEDED", f"task {task_id} reached {max_attempts} penalizing rejections"
            )
        # G08/PROV-02: valida runner contra o registro do swarm quando strict
        validate_runner_id(resolve_runner()["runner_id"], root=self.root, policy=policy)
        current_seq = next_event_seq(events)
        new_events: list[dict[str, Any]] = []
        files_written = 0
        planned_effects: dict[str, Any] | None = None
        effects_for_result: list[dict[str, Any]] = []
        try:
            validated_event, file_updates = validate_agent_output(agent_output, schema, contract, task, policy)
            if validated_event["action"] == "claim":
                assert_claim_admissible(known_tasks, task)
                assert_task_ready(task, policy)
            if validated_event["action"] == "complete" and task.get("executable_checks"):
                ev_events = parse_event_store(self.root) if replay.used_snapshot else events
                validate_evidence(self.root, ev_events, actor, agent_output)
            file_updates = _normalize_file_updates(self.root, file_updates)
            validate_file_update_resource_limits(file_updates, policy, task)
            file_updates = resolve_external_file_updates(self.root, task, file_updates)
            validate_resolved_file_boundaries(file_updates, contract, task, policy)
            from .identity import authorize_agent_event

            validated_event.update(
                authorize_agent_event(
                    root=self.root,
                    events=events,
                    actor=actor,
                    task=task,
                    action=validated_event["action"],
                    decision=str(validated_event.get("decision") or ""),
                    authorization=authorization,
                    policy=policy,
                )
            )
            if request_id:
                validated_event.update(_request_id=request_id, _request_digest=digest)
            agent_event = make_event(
                current_seq, actor=actor, action=validated_event["action"], payload=validated_event
            )
            candidate_events = [agent_event]
            apply_events(state, [agent_event])
            if file_updates:
                if dry_run:
                    effects = _dry_run_file_effects(self.root, file_updates, task_id=task["task_id"])
                else:
                    planned_effects, effects = plan_file_updates(
                        self.root, file_updates, task_id=task["task_id"]
                    )
                write_event = make_event(
                    current_seq + 1,
                    actor="orchestrator",
                    action="orchestrator.file.write",
                    payload=_file_write_payload(task_id, effects),
                )
                effects_for_result = effects
                candidate_events.append(write_event)
                apply_events(state, [write_event])
                files_written += len(file_updates)
            attach_delivery(self.root, agent_event, task, effects_for_result, policy=policy)
            if validated_event["action"] == "issue.report":
                # M-03: validacao interna em build_hotfix_event (raise_on_invalid=True).
                hotfix_event = build_hotfix_event(events + candidate_events, validated_event)
                if hotfix_event:
                    candidate_events.append(hotfix_event)
                    apply_events(state, [hotfix_event])
            if validated_event["action"] == "review":
                resolve_event = build_issue_resolve_event(events + candidate_events, task, validated_event)
                if resolve_event:
                    candidate_events.append(resolve_event)
                    apply_events(state, [resolve_event])
            new_events.extend(candidate_events)
        except Exception as exc:
            record_submission_rejection(
                self.root, exc, activity_event, actor, events, dry_run=dry_run, authorization=authorization
            )
            raise
        all_events = events + new_events
        from .constants import PROJECTOR_VERSION
        from .identity_history import validate_identity_history

        if dry_run:  # Real writes authenticate the final history under the store lock.
            id_base = (
                parse_event_store(self.root)
                if replay.used_snapshot
                and (
                    replay.has_actor_events
                    or any(e["action"].startswith("actor.") for e in replay.tail_events)
                )
                else events
            )
            validate_identity_history(self.root, id_base + new_events)
        if all_tasks_done(state_tasks(state)) and projection_summary(state)["status"] != "success":
            run_end = make_event(
                next_event_seq(all_events),
                actor="orchestrator",
                action="run.end",
                payload={"status": "success"},
            )
            all_events.append(run_end)
            new_events.append(run_end)
            apply_events(state, [run_end], verify_hashes="none")
        final_run = projection_summary(state)
        if new_events:
            new_events[-1]["projection_hash_after"] = final_run["projection_hash_sha256"]
            new_events[-1]["projector_version"] = PROJECTOR_VERSION
        if not dry_run:
            try:
                committed = self._append_events_transactionally(
                    events,
                    new_events,
                    base_hash=base_hash,
                    result_task_id=task_id if include_task else None,
                    precommit=lambda current: revalidate_submission(
                        self.root, current, task, file_updates, guard
                    ),
                    postcommit=lambda: commit_file_plan(self.root, planned_effects, commit_fn=commit_staged),
                    planned_effects=planned_effects,
                )
            except Exception as exc:
                record_submission_rejection(
                    self.root,
                    exc,
                    activity_event,
                    actor,
                    events,
                    dry_run=dry_run,
                    authorization=authorization,
                )
                raise
            final_run.update({key: committed[key] for key in ("last_event_seq", "projection_hash_sha256")})
        result = {
            "status": "dry_run" if dry_run else "accepted",
            "actor": actor,
            "task_id": task_id,
            "action": validated_event["action"],
            "events_appended": len(new_events),
            "files_written": files_written,
            "last_event_seq": final_run["last_event_seq"],
            "verify_status": final_run["verify_status"],
            "projection_hash_sha256": final_run["projection_hash_sha256"],
        }
        if dry_run:
            result["would_append_events"] = len(new_events)
            result["simulated_last_event_seq"] = result["last_event_seq"]
            result["simulated_projection_hash_sha256"] = result["projection_hash_sha256"]
            external_effects = [
                {
                    "target": effect.get("target"),
                    "source": effect.get("source_path") or effect.get("path"),
                    "resolved_path": effect.get("absolute_path"),
                    "target_path": effect.get("target_path"),
                    "allowed": True,
                }
                for effect in effects_for_result
                if effect.get("effect_scope") == "external"
            ]
            if external_effects:
                result["external_effects"] = external_effects
        elif include_task:
            result["task"] = committed["task"]
        return result

    def process(self, dry_run: bool = False) -> dict[str, Any]:
        inbox = self.root / ".roadmap" / "inbox"
        if not inbox.exists():
            return {"processed": 0, "accepted": 0, "rejected": 0, "results": []}
        done_dir = inbox / "done"
        rejected_dir = inbox / "rejected"
        done_dir.mkdir(parents=True, exist_ok=True)
        rejected_dir.mkdir(parents=True, exist_ok=True)
        files = sorted(inbox.glob("*.json"))
        results: list[dict[str, Any]] = []
        accepted = 0
        rejected = 0
        for filepath in files:
            name = filepath.stem
            if "__" in name:
                actor, _task_id = name.split("__", 1)
            else:
                actor = "agent-external"
            try:
                agent_output = json.loads(filepath.read_text(encoding="utf-8"))
                result = self.submit(agent_output, actor=actor, dry_run=dry_run)
                results.append(result)
                accepted += 1
                if not dry_run:
                    filepath.rename(done_dir / filepath.name)
            except (ESAAError, json.JSONDecodeError) as exc:
                error_info = {"status": "rejected", "file": filepath.name, "error": str(exc)}
                if isinstance(exc, ESAAError):
                    error_info["error_code"] = exc.code
                    error_info["error"] = exc.message
                results.append(error_info)
                rejected += 1
                if not dry_run:
                    filepath.rename(rejected_dir / filepath.name)
        return {"processed": len(files), "accepted": accepted, "rejected": rejected, "results": results}

    def _accept_agent_output(
        self,
        events: list[dict[str, Any]],
        new_events: list[dict[str, Any]],
        task: dict[str, Any],
        output: dict[str, Any],
        schema: dict[str, Any],
        contract: dict[str, Any],
        dry_run: bool,
        wave_write_set: list[str] | None = None,
        staged_file_effects: list[dict[str, Any]] | None = None,
        limit_checks: list[tuple[dict[str, Any], list[dict[str, Any]]]] | None = None,
    ) -> int:
        current_seq = next_event_seq(events + new_events)
        policy = self._policy()
        activity_event, file_updates = validate_agent_output(output, schema, contract, task, policy)
        validate_evidence(self.root, events + new_events, self.adapter.agent_id, output)
        file_updates = _normalize_file_updates(self.root, file_updates)
        validate_file_update_resource_limits(file_updates, policy, task)
        file_updates = resolve_external_file_updates(self.root, task, file_updates)
        validate_resolved_file_boundaries(file_updates, contract, task, policy)
        known_roadmap, _, _ = materialize(events + new_events)
        known_task_ids = {item["task_id"] for item in known_roadmap.get("tasks", [])}
        candidate_events: list[dict[str, Any]] = []
        if task["task_id"] not in known_task_ids:
            task_payload = {
                "task_id": task["task_id"],
                "task_kind": task["task_kind"],
                "title": task["title"],
                "description": task.get("description", task["title"]),
                "depends_on": list(task.get("depends_on", [])),
                "targets": list(task.get("targets", [])),
                "outputs": task.get("outputs", {"files": []}),
            }
            if "resource_limits" in task:
                task_payload["resource_limits"] = dict(task["resource_limits"])
            if task.get("executable_checks"):
                from .verification_config import validate_check_ids

                task_payload["executable_checks"] = validate_check_ids(
                    task["executable_checks"], events + new_events
                )
            candidate_events.append(
                make_event(current_seq, actor="orchestrator", action="task.create", payload=task_payload)
            )
            current_seq += 1
        agent_event = make_event(
            current_seq, actor=self.adapter.agent_id, action=activity_event["action"], payload=activity_event
        )
        candidate_events.append(agent_event)
        from .identity_history import validate_identity_history

        validate_identity_history(self.root, events + new_events + candidate_events)
        _ = materialize(events + new_events + candidate_events)
        files_written = 0
        local_plan: dict[str, Any] | None = None
        accepted_write_set: list[str] = []
        if file_updates:
            current_write_set = normalize_write_set(item["path"] for item in file_updates)
            if wave_write_set is not None and conflict_between_sets(wave_write_set, current_write_set):
                conflict = explain_conflict(wave_write_set, current_write_set)
                raise ESAAError("WRITE_CONFLICT", json.dumps(conflict, ensure_ascii=False, sort_keys=True))
            if dry_run:
                effects = _dry_run_file_effects(self.root, file_updates, task_id=task["task_id"])
            else:
                local_plan, effects = plan_file_updates(self.root, file_updates, task_id=task["task_id"])
            write_event = make_event(
                next_event_seq(events + new_events + candidate_events),
                actor="orchestrator",
                action="orchestrator.file.write",
                payload=_file_write_payload(task["task_id"], effects),
            )
            candidate_events.append(write_event)
            _ = materialize(events + new_events + candidate_events)
            files_written += len(file_updates)
            accepted_write_set = current_write_set
        attach_delivery(self.root, agent_event, task, effects if file_updates else [], policy=policy)
        if activity_event["action"] == "issue.report":
            # M-03: validacao interna em build_hotfix_event (raise_on_invalid=True).
            hotfix_event = build_hotfix_event(events + new_events + candidate_events, activity_event)
            if hotfix_event:
                candidate_events.append(hotfix_event)
                _ = materialize(events + new_events + candidate_events)
        if activity_event["action"] == "review":
            resolve_event = build_issue_resolve_event(
                events + new_events + candidate_events, task, activity_event
            )
            if resolve_event:
                candidate_events.append(resolve_event)
                _ = materialize(events + new_events + candidate_events)
        if staged_file_effects is not None and local_plan is not None:
            staged_file_effects.append(local_plan)
        if wave_write_set is not None:
            wave_write_set.extend(accepted_write_set)
        new_events.extend(candidate_events)
        if limit_checks is not None and file_updates:
            limit_checks.append((task, file_updates))
        return files_written
