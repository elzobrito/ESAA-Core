"""Deterministic checks on the task itself, independent of the local filesystem."""

from __future__ import annotations

import re
from typing import Any

from .errors import ESAAError
from .reject_codes import TASK_NOT_SELF_CONTAINED

_INLINE = re.compile(r"(?:^|\s)(?:aceite|critérios? de aceite|acceptance(?: criteria)?)\s*:", re.I)
_EXTERNAL = re.compile(
    r"\b(?:conforme (?:o )?(?:combinado|conversado|discutido)|como (?:falamos|discutimos)|na conversa anterior|as (?:discussed|agreed)|previous (?:chat|conversation))\b",
    re.I,
)
_GENERIC = {
    "",
    "tbd",
    "todo",
    "a definir",
    "pendente",
    "ok",
    "done",
    "pronto",
    "funciona",
    "deve funcionar",
    "tudo funcionando",
    "melhorar o sistema",
    "resolver o problema",
    "corrigir o erro",
    "fazer o necessário",
    "fix the issue",
    "make it work",
    "should work",
    "all good",
    "a combinar",
    "funcionar",
    "works",
    "working",
    "looks good",
    "implementar",
    "fix",
    "melhorar",
    "resolver",
    "corrigir",
    "fazer",
    "ajustar",
    "como esperado",
    "as expected",
    "funcionar corretamente",
    "works correctly",
    "objective",
    "objetivo",
    "testar",
    "test",
    "validar",
}


def _normalized(value: str) -> str:
    return " ".join(re.findall(r"\w+", value.casefold()))


def acceptance_criteria(task: dict[str, Any]) -> list[str]:
    return list(
        task.get("acceptance_criteria") or _INLINE.split(task.get("description") or "", maxsplit=1)[1:]
    )


def assess(
    task: dict[str, Any],
    policy: dict[str, Any],
    *,
    lint_errors: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    mode = policy.get("task_readiness", "advisory")
    gaps: list[dict[str, Any]] = []

    def gap(field: str, code: str, suggestion: str) -> None:
        gaps.append(
            dict(
                field=field,
                code=code,
                suggestion=suggestion,
                severity="error" if mode == "strict" else "warning",
            )
        )

    parts = _INLINE.split(task.get("description") or "", maxsplit=1)
    objective = _normalized(parts[0])
    if objective in _GENERIC or objective == _normalized(task.get("title") or ""):
        gap(
            "description",
            "OBJECTIVE",
            "Specify the change, its subject and expected behavior beyond the title",
        )
    criteria = acceptance_criteria(task)
    if not criteria:
        gap("acceptance_criteria", "CRITERIA", "Provide observable results or an explicit Aceite: section")
    seen = set()
    for i, criterion in enumerate(criteria):
        field = f"acceptance_criteria[{i}]"
        normalized = _normalized(criterion)
        if normalized in _GENERIC or normalized in {objective, _normalized(task.get("title") or "")}:
            gap(field, "VAGUE_CRITERION", "Name the outcome and how to observe it")
        elif normalized in seen:
            gap(field, "DUPLICATE_CRITERION", "Remove the duplicate or specify a distinct outcome")
        seen.add(normalized)
        if _EXTERNAL.search(criterion):
            gap(field, "EXTERNAL_CONTEXT", "Include the referenced decision in the criterion")
    if _EXTERNAL.search(parts[0]):
        gap("description", "EXTERNAL_CONTEXT", "Include the referenced decision in the task")
    if task.get("task_kind") == "impl" and not any(
        p.strip() for p in task.get("outputs", {}).get("files", [])
    ):
        gap("outputs.files", "NO_OUTPUT", "Specify intended files")
    for err in lint_errors or []:
        if err.get("severity") == "error":
            gaps.append(
                dict(
                    field=str(err.get("field") or "task"),
                    code=str(err.get("code") or "LINT_ERROR"),
                    suggestion=str(err.get("suggestion") or "Resolve lint error"),
                    severity="error",
                )
            )
    blocked = bool(gaps) and mode == "strict"
    return dict(
        mode=mode,
        method="rules-v1",
        sufficient=not gaps,
        blocked=blocked,
        code=TASK_NOT_SELF_CONTAINED if blocked else None,
        findings=gaps,
    )


def assert_task_ready(task: dict[str, Any], policy: dict[str, Any]) -> None:
    if policy.get("task_readiness") == "strict" and assess(task, policy)["blocked"]:
        raise ESAAError(
            TASK_NOT_SELF_CONTAINED,
            "Inspect task lint and amend the task before claim",
            penalizes_counter=False,
        )
