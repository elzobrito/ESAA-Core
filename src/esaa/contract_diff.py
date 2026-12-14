"""Read-only contract comparison. Only explicitly supported additions are planned."""

from __future__ import annotations

import copy
import json
from importlib import resources
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator, SchemaError

from .errors import ESAAError

Row = dict[str, Any]
SCHEMAS = ("agent_result.schema.json", "roadmap.schema.json")
TASK_FIELDS = ("acceptance_criteria", "required_review_mode", "task_type", "resource_limits")


def _properties(schema: Row, agent: bool) -> tuple[str, Row]:
    owner = schema["properties"]["activity_event"] if agent else schema["properties"]["tasks"]["items"]
    path = "/properties/activity_event" if agent else "/properties/tasks/items"
    if "$ref" in owner:
        ref = owner["$ref"]
        if not ref.startswith(("#/$defs/", "#/definitions/")):
            raise ValueError
        path = ref[1:]
        owner = schema
        for key in path[1:].split("/"):
            owner = owner[key.replace("~1", "/").replace("~0", "~")]
    props = owner["properties"]
    if not isinstance(props, dict):
        raise ValueError
    return path + "/properties", props


def _rules(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            k: _rules(v)
            for k, v in value.items()
            if k not in {"description", "title", "$comment", "examples"}
        }
    if isinstance(value, list):
        return [_rules(v) for v in value]
    return value


def compare(active: dict[str, Row]) -> tuple[Row, dict[str, Row]]:
    """Return public findings and private candidate documents without changing input."""
    fields: dict[str, list[str]] = {k: [] for k in ("missing", "incompatible", "customized")}
    details = []
    candidates = copy.deepcopy(active)
    for name in SCHEMAS:

        def record(kind: str, key: str, path: str, reason: str, schema_name: str = name) -> None:
            fields[kind].append(key)
            details.append(
                dict(
                    schema=schema_name,
                    path=path,
                    field=key,
                    kind=kind,
                    reason=reason,
                    action={"missing": "add", "customized": "preserve", "incompatible": "inspect_contract"}[
                        kind
                    ],
                )
            )

        template = json.loads(resources.files("esaa").joinpath("templates", name).read_text(encoding="utf-8"))
        schema = candidates[name]
        agent = name == SCHEMAS[0]
        try:
            Draft202012Validator.check_schema(schema)
            base, props = _properties(schema, agent)
            _, wanted = _properties(template, agent)
            keys = ("review_mode",) if agent else TASK_FIELDS
            for key in keys:
                path = base + "/" + key
                if key not in props:
                    record("missing", key, path, "absent")
                    props[key] = wanted[key]
                elif props[key] != wanted[key]:
                    if _rules(props[key]) != _rules(wanted[key]):
                        record("incompatible", key, path, "different_constraints")
                    else:
                        record("customized", key, path, "local_annotations")
            for key in sorted(set(props) - set(wanted)):
                record(
                    "customized",
                    key,
                    base + "/" + key.replace("~", "~0").replace("/", "~1"),
                    "local_extension",
                )
            if agent:
                path = "/properties/file_updates/items/oneOf"
                arms = schema["properties"]["file_updates"]["items"]["oneOf"]
                if not isinstance(arms, list):
                    raise ValueError
                variants = [
                    a
                    for a in arms
                    if isinstance(a, dict)
                    and ("binary" in a.get("required", []) or "binary" in a.get("properties", {}))
                ]
                binary = next(
                    a
                    for a in template["properties"]["file_updates"]["items"]["oneOf"]
                    if "binary" in a.get("required", [])
                )
                if not variants:
                    record("missing", "binary", path, "absent")
                    arms.append(binary)
                elif variants != [binary]:
                    record("incompatible", "binary", path, "different_variant")
        except (KeyError, TypeError, ValueError, AttributeError, SchemaError):
            record("incompatible", name, "", "invalid_or_unsupported_structure")
    return (
        dict(
            fields=fields,
            details=details,
            migration_required=bool(fields["missing"] or fields["incompatible"]),
            safe_to_apply=not fields["incompatible"],
        ),
        candidates,
    )


def load_contracts(root: Path) -> dict[str, Row]:
    docs = {}
    for name in SCHEMAS:
        path = root / ".roadmap" / name
        try:
            docs[name] = json.loads(path.read_bytes())
        except FileNotFoundError as exc:
            raise ESAAError("SCHEMA_MISSING", f"missing {name}") from exc
        except (OSError, ValueError) as exc:
            raise ESAAError("CONTRACT_MIGRATE_INVALID", f"unreadable {name}") from exc
        if not isinstance(docs[name], dict):
            raise ESAAError("CONTRACT_MIGRATE_INVALID", f"invalid {name}")
    return docs


def diagnose_contracts(root: Path) -> Row:
    try:
        return compare(load_contracts(root))[0]
    except ESAAError as exc:
        return dict(error_code=exc.code, safe_to_apply=False, migration_required=None)


def migration_error(root: Path, error: ESAAError) -> tuple[ESAAError, Row]:
    """Translate only validation failures involving missing managed keys."""
    from jsonschema import ValidationError

    failure = error.__cause__
    if error.code == "CONTRACT_MIGRATE_CONFLICT":
        diff = diagnose_contracts(root)
        return error, {"contract_diff": diff, "next_step": "inspect_contract"}
    if error.code != "SCHEMA_INVALID" or not isinstance(failure, ValidationError):
        return error, {}
    if not isinstance(failure.instance, dict):
        return error, {}
    path = list(failure.absolute_path)
    if failure.validator == "additionalProperties" and (
        path == ["activity_event"] or (len(path) == 2 and path[0] == "tasks")
    ):
        unknown = set(failure.instance) - set(failure.schema.get("properties", {}))
    elif path[:1] == ["file_updates"] and failure.validator == "oneOf" and "binary" in failure.instance:
        unknown = {"binary"}
    else:
        return error, {}
    diff = diagnose_contracts(root)
    if not unknown or not unknown <= set(diff.get("fields", {}).get("missing", [])):
        return error, {}
    if not diff["safe_to_apply"]:
        return ESAAError("CONTRACT_MIGRATE_CONFLICT", "Inspect incompatible contract fields", False), dict(
            contract_diff=diff, next_step="inspect_contract"
        )
    return ESAAError(
        "CONTRACT_MIGRATION_REQUIRED",
        "Run esaa contract migrate --dry-run before esaa contract migrate",
        False,
    ), dict(contract_diff=diff, next_step="contract migrate --dry-run", operator_action="contract migrate")
