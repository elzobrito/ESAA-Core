from __future__ import annotations


class ESAAError(Exception):
    """Domain error with a stable error code.

    penalizes_counter=False indica que a rejeicao nao deve incrementar o
    contador de tentativas (ex.: PRIOR_STATUS_MISMATCH e lag de contexto).
    """

    def __init__(self, code: str, message: str, penalizes_counter: bool = True) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.penalizes_counter = penalizes_counter


class CorruptedStoreError(ESAAError):
    pass


def recovery_hint(code: str) -> dict[str, object]:
    """Never imply a failing response proves a transaction was rolled back."""
    category, operation = {
        "BLOCKED_ENVIRONMENT": ("environment", "check_owner_environment"),
        "PRIOR_STATUS_MISMATCH": ("stale_context", "dispatch-context"),
        "PROJECTION_DRIFT": ("projection", "verify"),
        "JSONL_INVALID": ("integrity", "halt"),
        "ACTOR_AUTH_FAILED": ("authorization", "request_authorization"),
        "BOUNDARY_VIOLATION": ("scope", "dispatch-context"),
        "VERIFICATION_REQUIRED": ("evidence", "verification.run"),
    }.get(code, ("unknown", "inspect_state"))
    return dict(
        category=category,
        operation=operation,
        retryable=False,
        requires_human=category in {"environment", "authorization", "integrity", "unknown"},
        commit_state="unknown",
    )
