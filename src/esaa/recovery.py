"""Versioned advice only. No command execution, retries or writes."""

from __future__ import annotations

from typing import Any

from .reject_codes import ALL_CODES

_RULES: dict[str, tuple[str, str, str, str]] = {}


def _register(category: str, strategy: str, entries: dict[str, tuple[str, str]]) -> None:
    for code, (operation, step) in entries.items():
        if code in _RULES:
            raise ValueError(f"duplicate recovery rule: {code}")
        _RULES[code] = category, strategy, operation, step


_register(
    "workflow",
    "refresh",
    {
        "ACTION_COLLAPSE": ("dispatch-context", "separate_claim_and_complete"),
        "INVALID_TRANSITION": ("dispatch-context", "select_expected_action"),
        "MISSING_CLAIM": ("dispatch-context", "confirm_claim_before_complete"),
        "MISSING_COMPLETE": ("dispatch-context", "confirm_complete_before_review"),
        "WORKFLOW_GATE_VIOLATION": ("dispatch-context", "satisfy_unmet_requirements"),
        "TASK_SUPERSEDED": ("eligible", "select_replacement_task"),
        "DEPENDENCY_NOT_DONE": ("eligible", "wait_for_dependencies_done"),
        "IMMUTABLE_DONE_VIOLATION": ("issue.report", "report_issue_against_done"),
        "TASK_NOT_FOUND": ("state", "resolve_task_id"),
        "ISSUE_NOT_FOUND": ("state", "resolve_issue_id"),
        "LESSON_NOT_FOUND": ("lesson.list", "resolve_lesson_id"),
        "LESSON_NOT_PROPOSED": ("lesson.list", "select_proposed_lesson"),
        "LOCK_VIOLATION": ("dispatch-context", "confirm_current_assignee"),
    },
)

_register(
    "stale_context",
    "refresh",
    {
        "PRIOR_STATUS_MISMATCH": ("dispatch-context", "rebuild_prior_status"),
        "STALE_STATE_HASH": ("dispatch-context", "rebuild_intent_with_fresh_context"),
        "STALE_STATE_SEQ": ("dispatch-context", "refresh_event_sequence"),
        "QUERY_CURSOR_STALE": ("restart_query", "restart_query_without_cursor"),
        "EDIT_BASE_MISMATCH": ("dispatch-context", "rebase_on_current_file"),
    },
)

_register(
    "conflict",
    "reconcile",
    {
        "REQUEST_IN_DOUBT": ("inspect_state", "reconcile_reserved_operation_and_external_effects"),
        "REQUEST_CONFLICT": ("inspect_state", "compare_request_id_and_payload"),
        "DUPLICATE_TASK": ("inspect_state", "compare_existing_task"),
        "WRITE_CONFLICT": ("inspect_state", "compare_persisted_revision"),
        "APPEND_VERIFY_FAILED": ("verify", "verify_append_and_file_effects"),
        "HOTFIX_ALREADY_EXISTS": ("inspect_state", "inspect_existing_hotfix"),
        "PLUGIN_TARGET_EXISTS": ("inspect_state", "compare_existing_plugin"),
        "BOOTSTRAP_TARGET_EXISTS": ("inspect_state", "compare_installed_templates"),
        "ACTOR_BOOTSTRAP_EXISTS": ("inspect_state", "inspect_existing_registry"),
        "ACTOR_DUPLICATE": ("inspect_state", "compare_registered_identity"),
        "CHAIN_ALREADY_ANCHORED": ("verify", "compare_existing_anchor"),
    },
)

_register(
    "scope",
    "correct",
    {
        "BOUNDARY_VIOLATION": ("dispatch-context", "restrict_paths_to_granted_scope"),
        "TASK_SCOPE_VIOLATION": ("dispatch-context", "restrict_paths_to_task_outputs_or_targets"),
        "EXTERNAL_ROOT_NOT_ALLOWED": ("dispatch-context", "remove_unapproved_external_root"),
        "HOTFIX_SCOPE_INVALID": ("dispatch-context", "align_with_hotfix_scope"),
    },
)

_register(
    "environment",
    "correct",
    {
        "GOVERNANCE_FILES_MISSING": ("bootstrap --profile public", "run_bootstrap"),
    },
)

_register(
    "authorization",
    "escalate",
    {
        "ACTOR_AUTH_FAILED": ("request_authorization", "confirm_actor_credentials"),
        "ACTOR_BOOTSTRAP_REQUIRED": ("request_authorization", "request_registry_initialization"),
        "ACTOR_NOT_REGISTERED": ("request_authorization", "request_actor_registration"),
        "ACTOR_SELF_ELEVATION": ("request_authorization", "require_independent_administrator"),
        "AUTH_EPOCH_UNSUPPORTED": ("request_authorization", "check_supported_authorization_epoch"),
        "AUTH_REPLAY": ("request_authorization", "reconcile_original_nonce_before_new_signature"),
        "AUTH_SIGNATURE_INVALID": ("request_authorization", "verify_signer_and_canonical_payload"),
        "OPERATOR_REQUIRED": ("request_authorization", "route_to_operator"),
        "ORCHESTRATOR_IMPERSONATION": ("request_authorization", "select_non_reserved_actor"),
        "PRINCIPAL_UNBOUND": ("request_authorization", "request_principal_binding"),
        "REVIEW_ROLE_VIOLATION": ("request_authorization", "select_authorized_qa"),
        "SELF_REVIEW_FORBIDDEN": ("request_authorization", "require_independent_reviewer"),
        "RUNNER_UNKNOWN": ("request_authorization", "select_registered_runner"),
    },
)

_register(
    "policy",
    "escalate",
    {
        "LOCK_TAKEOVER": ("request_operator", "require_authorized_reassignment"),
        "MAX_ATTEMPTS_EXCEEDED": ("request_operator", "review_failed_attempts"),
        "LIMITS_CHANGE_BLOCKED": ("request_operator", "review_active_resource_policy"),
        "CLEAR_REQUIRES_FORCE": ("request_operator", "obtain_explicit_clear_approval"),
        "INIT_BLOCKED": ("request_operator", "inspect_existing_governance"),
        "POLICY_INVALID": ("request_operator", "validate_runtime_policy"),
        "CONTRACT_MIGRATION_REQUIRED": ("contract migrate --dry-run", "preview_additive_contract_migration"),
        "CONTRACT_MIGRATE_CONFLICT": ("request_operator", "compare_local_contract_changes"),
        "CONTRACT_MIGRATE_INVALID": ("request_operator", "validate_migration_source"),
        "BOOTSTRAP_MERGE_AMBIGUOUS": ("request_operator", "resolve_template_conflict"),
        "VERIFICATION_NOT_ENABLED": ("request_operator", "request_verification_policy"),
        "VERIFICATION_CONFIG_INVALID": ("request_operator", "validate_check_configuration"),
        "RESOURCE_LIMIT_EXCEEDED": ("request_operator", "reduce_workload_within_limits"),
    },
)

_register(
    "integrity",
    "halt",
    {
        "ANCHOR_MISMATCH": ("halt", "compare_trusted_anchor"),
        "ANCHOR_MISSING": ("halt", "locate_trusted_anchor"),
        "CHAIN_BROKEN": ("halt", "inspect_first_broken_link"),
        "CHAIN_NOT_ANCHORED": ("halt", "confirm_chain_provenance"),
        "EVENT_ID_DUPLICATE": ("halt", "investigate_duplicate_event"),
        "EVENT_MISSING_FIELDS": ("halt", "inspect_incomplete_event"),
        "EVENT_SCHEMA_INVALID": ("halt", "inspect_invalid_event"),
        "EVENT_SEQ_INVALID": ("halt", "inspect_sequence_value"),
        "EVENT_SEQ_NON_MONOTONIC": ("halt", "inspect_event_order"),
        "EVENT_STORE_MISSING": ("halt", "locate_authoritative_store"),
        "JSONL_INVALID": ("halt", "isolate_invalid_log_line"),
        "ROADMAP_LOCK_INVALID": ("halt", "inspect_lock_metadata"),
        "SNAPSHOT_ARCHIVE_MISSING": ("halt", "locate_matching_archive"),
        "SNAPSHOT_BEFORE_UNVERIFIED": ("halt", "verify_snapshot_predecessor"),
        "SNAPSHOT_TAIL_MISSING": ("halt", "locate_matching_tail"),
        "TRUST_MISMATCH": ("halt", "verify_pinned_identity"),
        "TRUST_ROLLBACK": ("halt", "investigate_trust_history"),
        "UNSUPPORTED_EVENT_SCHEMA_VERSION": ("halt", "locate_compatible_reader"),
        "PLUGIN_FORBIDDEN_FILE": ("halt", "quarantine_forbidden_plugin_file"),
        "PLUGIN_LOCK_INVALID": ("halt", "verify_plugin_lock"),
        "ARTIFACT_MISSING": ("halt", "locate_effect_artifact"),
        "ARTIFACT_INVALID": ("halt", "inspect_effect_artifact"),
        "ARTIFACT_INVALID_JSON": ("halt", "inspect_artifact_encoding"),
        "ARTIFACT_NO_HASH": ("halt", "verify_artifact_provenance"),
        "ARTIFACT_HASH_MISMATCH": ("halt", "investigate_artifact_digest"),
        "ARTIFACT_CONTENT_HASH_MISMATCH": ("halt", "investigate_blob_digest"),
    },
)

_register(
    "environment",
    "escalate",
    {
        "BLOCKED_ENVIRONMENT": ("check_owner_environment", "restore_owner_trust_environment"),
        "BINARY_PLATFORM_UNSUPPORTED": ("check_owner_environment", "select_supported_platform"),
        "SCHEMA_MISSING": ("check_owner_environment", "locate_governance_schema"),
        "WORKSPACE_INVALID": ("check_owner_environment", "validate_workspace_paths_and_configuration"),
        "ROADMAP_DIR_MISSING": ("check_owner_environment", "confirm_project_root"),
        "ROADMAP_NOT_FOUND": ("check_owner_environment", "locate_selected_roadmap"),
        "WRITE_PERMISSION": ("check_owner_environment", "check_store_write_permissions"),
        "DOCKER_DAEMON_UNAVAILABLE": ("check_owner_environment", "check_docker_context_and_daemon_access"),
        "DOCKER_IMAGE_UNAVAILABLE": ("check_owner_environment", "verify_local_pinned_image_access"),
        "DOCKER_PROBE_TIMEOUT": ("check_owner_environment", "check_docker_latency"),
        "DOCKER_MISSING": ("check_owner_environment", "provision_verification_runtime"),
        "VERIFICATION_UNAVAILABLE": ("check_owner_environment", "check_isolated_executor"),
    },
)

_register(
    "projection",
    "diagnose",
    {
        "PROJECTION_DRIFT": ("verify", "compare_projections_with_replay"),
        "PROJECTION_UNREADABLE": ("verify", "inspect_projection_readability"),
        "VERIFY_NOT_OK": ("verify", "inspect_verification_result"),
        "VERIFY_FAILED": ("verify", "inspect_recorded_verification"),
    },
)

_register(
    "evidence",
    "correct",
    {
        "MISSING_VERIFICATION": ("verification.run", "supply_required_verification_evidence"),
        "VERIFICATION_REQUIRED": ("verification.run", "run_required_checks"),
        "VERIFICATION_FAILED": ("verification.run", "correct_failed_check"),
        "VERIFICATION_STALE": ("verification.run", "refresh_evidence_for_current_revision"),
    },
)

_register(
    "input",
    "correct",
    {
        "BOOTSTRAP_FLAGS_CONFLICT": ("validate_input", "choose_compatible_bootstrap_flags"),
        "BOOTSTRAP_MERGE_INVALID": ("validate_input", "validate_merge_options"),
        "BOOTSTRAP_PROFILE_INVALID": ("validate_input", "select_supported_profile"),
        "EDIT_AMBIGUOUS": ("validate_input", "provide_unique_edit_anchor"),
        "EDIT_INVALID": ("validate_input", "validate_edit_structure"),
        "EDIT_TARGET_NOT_FOUND": ("validate_input", "locate_existing_edit_target"),
        "FILE_UPDATE_DUPLICATE_PATH": ("validate_input", "consolidate_updates_per_path"),
        "HOTFIX_INVALID": ("validate_input", "validate_hotfix_request"),
        "HOTFIX_ISSUE_NOT_FOUND": ("validate_input", "resolve_hotfix_issue"),
        "HOTFIX_ISSUE_NOT_OPEN": ("validate_input", "select_open_issue"),
        "HOTFIX_TARGET_NOT_DONE": ("validate_input", "confirm_target_is_done"),
        "HOTFIX_TARGET_NOT_FOUND": ("validate_input", "resolve_original_task"),
        "INPUT_INVALID": ("validate_input", "correct_input_format"),
        "INPUT_NOT_FOUND": ("validate_input", "locate_input_source"),
        "INVALID_ARGUMENT": ("help", "validate_cli_arguments"),
        "PLUGIN_INPUT_INVALID": ("validate_input", "validate_plugin_input"),
        "PLUGIN_INVALID_ID": ("validate_input", "correct_plugin_identifier"),
        "PLUGIN_INVALID_JSON": ("validate_input", "parse_plugin_manifest"),
        "PLUGIN_NOT_A_DIRECTORY": ("validate_input", "select_plugin_directory"),
        "PLUGIN_NOT_FOUND": ("validate_input", "locate_plugin_source"),
        "PLUGIN_NOT_INSTALLED": ("validate_input", "select_installed_plugin"),
        "PLUGIN_PATH_INVALID": ("validate_input", "restrict_plugin_path"),
        "PLUGIN_ROADMAP_INVALID": ("validate_input", "validate_plugin_roadmap"),
        "PLUGIN_SCHEMA_INVALID": ("validate_input", "validate_plugin_schema"),
        "PROJECT_PROFILE_INVALID": ("validate_input", "validate_project_profile"),
        "RESOURCE_LIMIT_INVALID": ("validate_input", "validate_limit_values"),
        "REVIEW_MODE_MISMATCH": ("validate_input", "match_required_review_mode"),
        "REVIEW_MODE_REQUIRED": ("validate_input", "supply_review_mode"),
        "ROADMAP_STATUS_INVALID": ("validate_input", "select_supported_roadmap_status"),
        "RUNNER_INVALID": ("validate_input", "correct_runner_identifier"),
        "SCHEMA_INVALID": ("dispatch-context", "validate_against_schema_slice"),
        "UNKNOWN_ACTION": ("dispatch-context", "select_supported_action"),
        "UNKNOWN_COMMAND": ("capabilities", "select_installed_command"),
        "TASK_NOT_SELF_CONTAINED": ("task lint", "amend_task_before_claim"),
        "VAGUE_CRITERION": ("validate_input", "specify_observable_result"),
        "DUPLICATE_CRITERION": ("validate_input", "deduplicate_acceptance_criteria"),
        "EXTERNAL_CONTEXT": ("validate_input", "embed_missing_decision"),
        "OBJECTIVE": ("validate_input", "describe_expected_behavior"),
        "CRITERIA": ("validate_input", "specify_measurable_criteria"),
        "UNKNOWN_TASK": ("validate_input", "resolve_dependency_id"),
        "CYCLE": ("validate_input", "remove_dependency_cycle"),
        "REFERENCE": ("validate_input", "validate_local_reference"),
        "NO_OUTPUT": ("validate_input", "specify_output_paths"),
    },
)

_register(
    "runtime",
    "reconcile",
    {
        "ADAPTER_EXECUTE_FAILED": ("inspect_state", "check_adapter_and_attempt_history"),
        "ATTEMPT_TIMEOUT": ("inspect_state", "inspect_expired_claim"),
        "LLM_PARSE_FAILED": ("inspect_state", "validate_agent_json_envelope"),
        "CONTEXT_UNAVAILABLE": ("dispatch-context", "retrieve_committed_context"),
        "EXIT_NONZERO": ("inspect_state", "inspect_command_result"),
    },
)

_register(
    "diagnostic",
    "escalate",
    {
        "INTERNAL_ERROR": ("request_operator", "preserve_diagnostics_and_reconcile"),
        "EVENT_TS_REGRESSION": ("request_operator", "inspect_clock_order"),
        "LEGACY_SCOPE_PATCH_UNSAFE": ("request_operator", "audit_legacy_scope"),
    },
)

_register(
    "concurrency",
    "reconcile",
    {
        "STORE_LOCK_TIMEOUT": ("inspect_state", "wait_for_store_lock"),
    },
)


def recovery_hint(code: str, *, read_only: bool = False, committed: bool = False) -> dict[str, Any]:
    """Only a confirmed read can have a nonzero same-request retry budget."""
    category, strategy, operation, step = _RULES.get(
        code, ("unknown", "halt", "inspect_state", "escalate_unknown_code")
    )
    retryable = code == "STORE_LOCK_TIMEOUT" and read_only and not committed
    if retryable:
        strategy, operation = "retry", "repeat_read"
    if committed and code == "CONTEXT_UNAVAILABLE":
        strategy = "refresh"
    hint = dict(
        version=1,
        category=category,
        strategy=strategy,
        operation=operation,
        step=step,
        retryable=retryable,
        max_retries=int(retryable),
        retry_after_ms=1000 if retryable else None,
        requires_human=strategy in {"escalate", "halt"}
        or code in {"APPEND_VERIFY_FAILED", "REQUEST_IN_DOUBT"},
        commit_state="committed" if committed else "read_only" if read_only else "unknown",
        reconcile_before_resubmit=not read_only or committed,
    )
    if code == "TASK_SCOPE_VIOLATION":
        hint["branches"] = [
            {
                "condition": "agent_path_error",
                "strategy": "correct",
                "operation": "dispatch-context",
                "step": "restrict_paths_to_task_outputs_or_targets",
                "requires_human": False,
            },
            {
                "condition": "incomplete_task_declaration",
                "strategy": "escalate",
                "operation": "request_operator",
                "step": "request_task_amend_from_operator",
                "requires_human": True,
            },
        ]
    return hint


def catalogue(code: str | None = None) -> dict[str, Any]:
    if code is not None:
        return dict(error_code=code, known=code in _RULES, recovery=recovery_hint(code))
    return dict(
        version=1,
        canonical=sorted(ALL_CODES),
        supplemental=sorted(_RULES.keys() - ALL_CODES),
        rules={key: recovery_hint(key) for key in sorted(_RULES)},
    )


# Deliberately exclude dry runs and commands that can write or consume stdin.
READS = {
    "eligible",
    "chain verify",
    "state",
    "doctor",
    "capabilities",
    "status",
    "task lint",
    "task list",
    "verification result",
    "verification show",
    "review-context",
}


def _annotate(items: list[dict[str, Any]], key: str = "code") -> None:
    for item in items:
        if item.get(key):
            item["recovery"] = recovery_hint(item[key])


def annotate_result(command: str, result: dict[str, Any]) -> None:
    """Decorate only CLI-owned fields after admission and hashing are complete."""
    if command == "recovery":
        return
    if command == "activity list":
        # Index advice separately. Historical event bytes are part of the chain.
        by_seq = {}
        for event in result["events"]:
            error = event["payload"].get("error_code")
            if event["action"] == "output.rejected" and isinstance(error, str):
                by_seq[str(event["event_seq"])] = recovery_hint(error)
        if by_seq:
            result["recovery_by_event_seq"] = by_seq
    if command == "process" and "results" in result:
        for row in result["results"]:
            if row.get("status") == "rejected":
                row.setdefault("error_code", "INPUT_INVALID")
        _annotate(result["results"], "error_code")
    if command == "doctor":
        _annotate(result.get("findings", []))
        _annotate(list(result["operations"].values()), "reason")
    if command == "task lint":
        _annotate(result.get("readiness", {}).get("findings", []))
        _annotate(result["findings"])
    if command == "verify":
        _annotate(result.get("warnings", []))
    if command == "dispatch-context" or "next_context" in result:
        context = result.get("next_context", result)
        _annotate(context.get("admission", {}).get("requirements", []))
    code = result.get("error_code")
    if result.get("chain_status") == "broken":
        code = code or "CHAIN_BROKEN"
    elif result.get("chain_status") == "blocked":
        code = code or "BLOCKED_ENVIRONMENT"
    if result.get("verify_status") in ("mismatch", "corrupted", "blocked"):
        code = code or ("PROJECTION_DRIFT" if result["verify_status"] == "mismatch" else "VERIFY_NOT_OK")
    if code:
        result["error_code"] = code
        result["recovery"] = recovery_hint(
            code, read_only=command in READS, committed=result.get("committed") is True
        )
    if result.get("context_error"):
        result["context_recovery"] = recovery_hint(result["context_error"], committed=True)


def verification_error(result: dict[str, Any]) -> str | None:
    """Keep the original result digest valid by emitting advice separately."""
    status = result.get("status")
    if status in ("passed", "dry_run"):
        return None
    if status == "stale":
        return "VERIFICATION_STALE"
    if status == "unavailable" or any(
        check.get("status") == "unavailable" for check in result.get("results", [])
    ):
        return "VERIFICATION_UNAVAILABLE"
    return "VERIFICATION_FAILED"


def legacy_hint(code: str) -> dict[str, Any]:
    hint = recovery_hint(code)
    return {k: hint[k] for k in ("category", "operation", "retryable", "requires_human", "commit_state")}
