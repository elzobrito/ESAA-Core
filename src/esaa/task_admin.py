from __future__ import annotations

import os
from typing import TYPE_CHECKING, Any

from .activity_admin import apply_activity_clear, plan_activity_clear
from .dispatch import build_minimal_context
from .errors import ESAAError
from .events import build_hotfix_event, make_event
from .notifications import (
    completion_alarm_enabled_from_env,
    play_transition_message,
    transition_messages_enabled_from_env,
)
from .project_profile import project_profile_view
from .projector import materialize, projection_summary, replay_state, state_tasks
from .provenance import ENV_RUNNER_ID
from .request_receipts import creation_receipt, keyed, request_lock, with_admission
from .runner_inputs import load_runtime_capabilities
from .runtime_policy import require_operator_runner
from .seeds import (
    find_planned_plugin_task,
    tasks_with_planned_plugins,
)
from .state_machine import allowed_actions_for, expected_action_for
from .store_runtime import (
    load_agent_contract,
    load_agent_result_schema,
    load_roadmap,
    next_event_seq,
    parse_event_store,
    require_task,
)
from .task_creation import build_task_create_payload, lint_and_check_create
from .validator import validate_boundary_grant

if TYPE_CHECKING:
    from pathlib import Path


class TaskAdminMixin:
    if TYPE_CHECKING:
        root: Path

        def _policy(self) -> dict[str, Any]: ...
        def _validate_roadmap_projection_schema(self, roadmap: dict[str, Any]) -> None: ...
        def _commit_orchestrator_events(
            self,
            candidate_events: list[dict[str, Any]],
            dry_run: bool = False,
            precommit: Any = None,
            postcommit: Any = None,
        ) -> dict[str, Any]: ...
        def verify(self) -> dict[str, Any]: ...
        def _submit_command(
            self,
            output: dict[str, Any],
            actor: str,
            task_id: str,
            dry_run: bool,
            authorization: dict[str, Any] | None = None,
        ) -> dict[str, Any]: ...
    def create_task(
        self,
        task_id: str,
        task_kind: str,
        title: str,
        description: str | None = None,
        outputs: list[str] | None = None,
        depends_on: list[str] | None = None,
        targets: list[str] | None = None,
        boundary_grant: list[str] | None = None,
        task_type: str | None = None,
        acceptance_criteria: list[str] | None = None,
        required_review_mode: str | None = None,
        supersedes: list[str] | None = None,
        dry_run: bool = False,
        *,
        executable_checks: list[str] | None = None,
        resource_limits: dict[str, int] | None = None,
        request_id: str | None = None,
    ) -> dict[str, Any]:
        require_operator_runner(self.root, "task create")
        intent: dict[str, Any] = dict(
            task_id=task_id,
            task_kind=task_kind,
            title=title,
            description=description,
            outputs=outputs,
            depends_on=depends_on,
            targets=targets,
            boundary_grant=boundary_grant,
            task_type=task_type,
            acceptance_criteria=acceptance_criteria,
            required_review_mode=required_review_mode,
            supersedes=supersedes,
            resource_limits=resource_limits,
        )
        with request_lock(self.root, request_id, dry_run):
            events = parse_event_store(self.root)
            receipt, metadata = creation_receipt(events, request_id, intent, executable_checks)
            if receipt:
                return receipt
            roadmap, _, _ = materialize(events)
            tasks, _ = tasks_with_planned_plugins(self.root, roadmap["tasks"])
            if any(task["task_id"] == task_id for task in tasks):
                raise ESAAError("DUPLICATE_TASK", f"task already exists: {task_id}")
            if resource_limits is not None:
                from .task_resource_limits import resolve_task_limits
                from .validator import resource_limits_from_policy

                policy = self._policy()
                try:
                    resolve_task_limits(
                        resource_limits_from_policy(policy),
                        policy.get("resource_limit_caps"),
                        resource_limits,
                    )
                except ValueError as exc:
                    raise ESAAError("RESOURCE_LIMIT_INVALID", str(exc)) from exc
            payload = build_task_create_payload(
                **intent, existing_task_ids={task["task_id"] for task in tasks}
            )
            payload.update(metadata)
            if executable_checks is not None:
                from .verification_config import validate_check_ids

                payload["executable_checks"] = validate_check_ids(executable_checks, events)
            event = make_event(
                next_event_seq(events), actor="orchestrator", action="task.create", payload=payload
            )
            preview_roadmap, _, _ = materialize(events + [event])
            self._validate_roadmap_projection_schema(preview_roadmap)
            lint = lint_and_check_create(self.root, task_id, events, preview_roadmap["tasks"], self._policy())
            result = self._commit_orchestrator_events([event], dry_run=dry_run)
            result["schema_validated"] = ".roadmap/roadmap.schema.json"
            if lint is not None:
                result["lint"] = lint
            return result

    def release_task(self, task_id: str, *, reason: str, dry_run: bool = False) -> dict[str, Any]:
        from .task_release import release_task

        return release_task(self, task_id, reason=reason, dry_run=dry_run)

    def clear_activity(
        self,
        force: bool = False,
        dry_run: bool = False,
        backup_dir: str = ".roadmap/backups",
    ) -> dict[str, Any]:
        require_operator_runner(self.root, "activity clear")
        result = plan_activity_clear(self.root, force=force, dry_run=dry_run, backup_dir=backup_dir)
        if dry_run:
            result.pop("_backup_path", None)
            result.pop("_raw", None)
            return result
        apply_activity_clear(self.root, result)
        verify = self.verify()
        result.update(
            {
                "last_event_seq": verify["last_event_seq"],
                "verify_status": verify["verify_status"],
                "projection_hash_sha256": verify["projection_hash_sha256"],
            }
        )
        return result

    def task_state(self, task_id: str) -> dict[str, Any]:
        events = parse_event_store(self.root)
        # AUD-O1-010: estado local do replay, sem copiar todas as tarefas para montar as views.
        state = replay_state(events)
        run = projection_summary(state)
        tasks, sources = tasks_with_planned_plugins(self.root, state_tasks(state))
        task = require_task({"tasks": tasks}, task_id)
        status = task["status"]
        return {
            "task": task,
            "source": sources.get(task_id, "event_store"),
            "expected_action": expected_action_for(status),
            "allowed_actions": list(allowed_actions_for(status)),
            "last_event_seq": run["last_event_seq"],
            "verify_status": run["verify_status"],
            "projection_hash_sha256": run["projection_hash_sha256"],
        }

    def dispatch_context(
        self,
        task_id: str,
        *,
        actor: str | None = None,
        candidate: dict[str, Any] | None = None,
        authorization: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        events = parse_event_store(self.root)
        roadmap, issues, lessons = materialize(events)
        project_profile = project_profile_view(events)
        tasks, sources = tasks_with_planned_plugins(self.root, roadmap["tasks"])
        roadmap = {**roadmap, "tasks": tasks}
        task = require_task(roadmap, task_id)
        from .context_guard import contract_digest

        revision = contract_digest(self.root)
        contract = load_agent_contract(self.root)
        schema = load_agent_result_schema(self.root)
        context = build_minimal_context(
            roadmap,
            task,
            contract,
            schema=schema,
            lessons=lessons.get("lessons", []),
            issues=issues.get("issues", []),
            project_profile=project_profile,
            root=self.root,
            actor=actor,
            runner=(os.environ.get(ENV_RUNNER_ID) or "").strip() or None,
        )
        context["last_event_seq"] = roadmap["meta"]["run"]["last_event_seq"]
        context["source"] = sources.get(task_id, "event_store")
        runtime_capabilities = load_runtime_capabilities(self.root)
        if runtime_capabilities:
            context["runtime_capabilities"] = runtime_capabilities
        from .admission import assess

        return assess(
            self.root, context, task, roadmap, events, contract, actor, candidate, authorization, revision
        )

    def claim_task(
        self,
        task_id: str,
        actor: str,
        notes: str | None = None,
        notify_transition: bool | None = None,
        dry_run: bool = False,
        authorization: dict[str, Any] | None = None,
        request_id: str | None = None,
    ) -> dict[str, Any]:
        admission = None if dry_run or request_id is not None else self._admit_planned_task_if_needed(task_id)
        activity_event: dict[str, Any] = {
            "action": "claim",
            "task_id": task_id,
            "prior_status": "todo",
        }
        if notes:
            activity_event["notes"] = notes
        result = self._submit_command(
            keyed({"activity_event": activity_event}, request_id),
            actor=actor,
            task_id=task_id,
            dry_run=dry_run,
            authorization=authorization,
        )
        with_admission(result, admission)
        should_notify = notify_transition
        if should_notify is None:
            should_notify = transition_messages_enabled_from_env()
        if should_notify and not dry_run and result.get("task", {}).get("status") == "in_progress":
            result["transition_notification"] = play_transition_message("in_progress")
        return result

    def complete_task(
        self,
        task_id: str,
        actor: str,
        checks: list[str],
        notes: str | None = None,
        file_updates: list[dict[str, str]] | None = None,
        issue_id: str | None = None,
        fixes: str | None = None,
        notify_transition: bool | None = None,
        dry_run: bool = False,
        execution_id: str | None = None,
        authorization: dict[str, Any] | None = None,
        request_id: str | None = None,
    ) -> dict[str, Any]:
        if not checks:
            raise ESAAError("INVALID_ARGUMENT", "complete requires at least one --check")
        task = self.task_state(task_id)["task"]
        activity_event: dict[str, Any] = {
            "action": "complete",
            "task_id": task_id,
            "prior_status": "in_progress",
            "notes": notes or f"Deterministic complete for {task_id}",
            "verification": {"checks": checks},
        }
        if execution_id is not None:
            activity_event["verification"]["execution_id"] = execution_id
        resolved_issue_id = issue_id or task.get("issue_id")
        resolved_fixes = fixes or task.get("fixes")
        if resolved_issue_id:
            activity_event["issue_id"] = resolved_issue_id
        if resolved_fixes:
            activity_event["fixes"] = resolved_fixes
        output: dict[str, Any] = {"activity_event": activity_event}
        if file_updates is not None:
            output["file_updates"] = file_updates
        result = self._submit_command(
            keyed(output, request_id),
            actor=actor,
            task_id=task_id,
            dry_run=dry_run,
            authorization=authorization,
        )
        should_notify = notify_transition
        if should_notify is None:
            should_notify = transition_messages_enabled_from_env()
        if should_notify and not dry_run and result.get("task", {}).get("status") == "review":
            result["transition_notification"] = play_transition_message("review")
        return result

    def review_task(
        self,
        task_id: str,
        actor: str,
        decision: str,
        tasks: list[str] | None = None,
        review_mode: str | None = None,
        notify_completion: bool | None = None,
        notify_transition: bool | None = None,
        dry_run: bool = False,
        authorization: dict[str, Any] | None = None,
        request_id: str | None = None,
    ) -> dict[str, Any]:
        previous_status = self.task_state(task_id)["task"]["status"]
        activity_event = {
            "action": "review",
            "task_id": task_id,
            "prior_status": "review",
            "decision": decision,
            "tasks": tasks or [task_id],
        }
        if review_mode:
            activity_event["review_mode"] = review_mode
        result = self._submit_command(
            keyed({"activity_event": activity_event}, request_id),
            actor=actor,
            task_id=task_id,
            dry_run=dry_run,
            authorization=authorization,
        )
        should_notify_transition = notify_transition
        if should_notify_transition is None:
            should_notify_transition = transition_messages_enabled_from_env()
        should_notify_completion = notify_completion
        if should_notify_completion is None:
            should_notify_completion = completion_alarm_enabled_from_env()
        final_status = result.get("task", {}).get("status")
        if (
            not dry_run
            and previous_status == "review"
            and final_status in {"in_progress", "done"}
            and (should_notify_transition or (should_notify_completion and final_status == "done"))
        ):
            notification = play_transition_message(final_status)
            result["transition_notification"] = notification
            if final_status == "done" and should_notify_completion:
                result["completion_notification"] = notification
        return result

    def report_issue(
        self,
        task_id: str,
        actor: str,
        issue_id: str,
        severity: str,
        title: str,
        symptom: str,
        repro_steps: list[str],
        fixes: str | None = None,
        dry_run: bool = False,
    ) -> dict[str, Any]:
        if not repro_steps:
            raise ESAAError("INVALID_ARGUMENT", "issue report requires at least one --repro-step")
        task = self.task_state(task_id)["task"]
        prior_status = task["status"]
        activity_event: dict[str, Any] = {
            "action": "issue.report",
            "task_id": task_id,
            "prior_status": prior_status,
            "issue_id": issue_id,
            "severity": severity,
            "title": title,
            "evidence": {"symptom": symptom, "repro_steps": repro_steps},
        }
        if fixes:
            activity_event["fixes"] = fixes
        return self._submit_command(
            {"activity_event": activity_event}, actor=actor, task_id=task_id, dry_run=dry_run
        )

    def reject_output(
        self,
        task_id: str,
        error_code: str,
        source_action: str,
        message: str,
        dry_run: bool = False,
    ) -> dict[str, Any]:
        require_operator_runner(self.root, "reject")
        event = make_event(
            next_event_seq(parse_event_store(self.root)),
            actor="orchestrator",
            action="output.rejected",
            payload={
                "task_id": task_id,
                "error_code": error_code,
                "message": message,
                "source_action": source_action,
            },
        )
        return self._commit_orchestrator_events([event], dry_run=dry_run)

    def create_hotfix(
        self,
        issue_id: str,
        fixes: str,
        scope_patch: list[str] | None = None,
        dry_run: bool = False,
        *,
        boundary_grant: list[str] | None = None,
        outputs: list[str] | None = None,
        executable_checks: list[str] | None = None,
    ) -> dict[str, Any]:
        require_operator_runner(self.root, "hotfix create")
        events = parse_event_store(self.root)
        if executable_checks is not None:
            from .verification_config import validate_check_ids

            executable_checks = validate_check_ids(executable_checks, events)
        # M-03: validacao agora ocorre dentro de build_hotfix_event.
        event = build_hotfix_event(
            events,
            {
                "issue_id": issue_id,
                "fixes": fixes,
                "scope_patch": ["src/hotfix/"] if scope_patch is None else scope_patch,
                "boundary_grant": validate_boundary_grant(boundary_grant or []),
                **({"outputs": {"files": outputs}} if outputs is not None else {}),
                **({"executable_checks": executable_checks} if executable_checks is not None else {}),
            },
        )
        if event is None:
            raise ESAAError(
                "HOTFIX_ALREADY_EXISTS", f"HF-{issue_id} already exists; use state and task amend while todo"
            )
        return self._commit_orchestrator_events([event], dry_run=dry_run)

    def resolve_issue(
        self,
        issue_id: str,
        hotfix_task_id: str | None = None,
        dry_run: bool = False,
    ) -> dict[str, Any]:
        require_operator_runner(self.root, "issue resolve")
        resolution: dict[str, Any] = {"status": "resolved_by_command"}
        if hotfix_task_id:
            resolution["hotfix_task_id"] = hotfix_task_id
        event = make_event(
            next_event_seq(parse_event_store(self.root)),
            actor="orchestrator",
            action="issue.resolve",
            payload={"issue_id": issue_id, "resolution": resolution},
        )
        return self._commit_orchestrator_events([event], dry_run=dry_run)

    def _admit_planned_task_if_needed(self, task_id: str) -> dict[str, Any] | None:
        # AUD-O1-010: se a tarefa ja esta materializada no roadmap, nao e tarefa planejada pendente.
        roadmap_path = self.root / ".roadmap" / "roadmap.json"
        if roadmap_path.is_file():
            try:
                roadmap = load_roadmap(self.root)
                if roadmap and any(t.get("task_id") == task_id for t in roadmap.get("tasks", [])):
                    return None
            except Exception:
                pass
        planned = find_planned_plugin_task(self.root, task_id)
        if planned is None:
            return None
        events = parse_event_store(self.root)
        # Tarefas so nascem de task.create/hotfix.create; basta olhar esses eventos.
        if any(
            e["action"] in {"task.create", "hotfix.create"}
            and (e.get("payload") or {}).get("task_id") == task_id
            for e in events
        ):
            return None
        event = make_event(
            next_event_seq(events),
            actor="orchestrator",
            action="task.create",
            payload=planned,
        )
        return self._commit_orchestrator_events([event], dry_run=False)
