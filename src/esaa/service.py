from __future__ import annotations

from collections.abc import Callable
from typing import Any

from .actor_admin import ActorAdminMixin
from .events import (
    build_hotfix_event,
    build_issue_resolve_event,
    dumps_pretty,
    make_event,
    validate_hotfix_request,
)
from .execution import ExecutionMixin
from .lesson_admin import LessonAdminMixin
from .project_profile_service import ProjectProfileMixin
from .seeds import (
    BASELINE_LESSONS,
    all_tasks_done,
    build_dispatch_context,
    find_planned_plugin_task,
    list_eligible_tasks,
    load_audit_seed,
    load_plugin_seeds,
    parallel_groups,
    seed_tasks,
    select_next_task,
    select_task_wave,
    tasks_with_planned_plugins,
)
from .service_core import ESAAServiceCore
from .submission import SubmissionMixin
from .task_admin import TaskAdminMixin
from .task_amend import TaskAmendMixin
from .task_limits_admin import TaskLimitsAdminMixin
from .verification_service import VerificationMixin


class ESAAService(
    VerificationMixin,
    LessonAdminMixin,
    ActorAdminMixin,
    TaskLimitsAdminMixin,
    TaskAmendMixin,
    TaskAdminMixin,
    SubmissionMixin,
    ExecutionMixin,
    ProjectProfileMixin,
    ESAAServiceCore,
):
    def write_once(self, method: str, request_id: str, **kwargs: Any) -> dict[str, Any]:
        """Apply one named service write with a stable key. Supply method arguments by name."""
        from inspect import signature

        from .errors import ESAAError
        from .write_requests import SERVICE_WRITES, execute_once

        command = SERVICE_WRITES.get(method)
        if method == "decide_lesson" and kwargs.get("decision") in ("approve", "reject"):
            command = "lesson " + kwargs["decision"]
        if not command:
            raise ESAAError("INVALID_ARGUMENT", "Unsupported write_once method")
        writer: Callable[..., dict[str, Any]] = getattr(self, method)
        bound = signature(writer).bind(**kwargs)
        bound.apply_defaults()
        if bound.arguments.get("dry_run") or bound.arguments.get("write_views") is False:
            return writer(**kwargs)
        result = execute_once(self.root, command, request_id, dict(bound.arguments), lambda: writer(**kwargs))
        if command == "verification run" and result.get("status") == "already_committed":
            return self.verification_result(result["run_id"])
        return result


__all__ = [
    "ESAAService",
    "make_event",
    "dumps_pretty",
    "validate_hotfix_request",
    "build_hotfix_event",
    "build_issue_resolve_event",
    "BASELINE_LESSONS",
    "seed_tasks",
    "load_plugin_seeds",
    "find_planned_plugin_task",
    "tasks_with_planned_plugins",
    "load_audit_seed",
    "all_tasks_done",
    "select_next_task",
    "select_task_wave",
    "list_eligible_tasks",
    "parallel_groups",
    "build_dispatch_context",
]
