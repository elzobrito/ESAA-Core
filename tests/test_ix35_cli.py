"""Exercise the parser inventory and restart a CLI at the post-effect boundary."""

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

from esaa.cli import _build_parser
from esaa.cli_handlers import CLI_HANDLERS
from esaa.write_requests import EVENT_WRITES, RESERVED_WRITES


def test_all_writes_classified():
    reads = {
        "activity list",
        "actor show",
        "capabilities",
        "chain verify",
        "dispatch-context",
        "doctor",
        "eligible",
        "input commands show",
        "input commands validate",
        "lesson list",
        "metrics",
        "plugin doctor",
        "plugin list",
        "plugin status",
        "plugin validate",
        "plugin-status",
        "profile show",
        "recovery",
        "resume",
        "review-context",
        "roadmap list",
        "roadmap status",
        "state",
        "status",
        "task lint",
        "task list",
        "verification result",
        "verification show",
        "verify",
        "vocabulary",
    }
    found = set()

    def walk(parser, path=()):
        if path in CLI_HANDLERS:
            name = " ".join(path)
            found.add(name)
            assert ("--request-id" in parser._option_string_actions) == (name not in reads)
        for action in parser._actions:
            if isinstance(action, argparse._SubParsersAction):
                for name, child in action.choices.items():
                    walk(child, (*path, name))

    walk(_build_parser())
    assert found == {" ".join(p) for p in CLI_HANDLERS}
    assert found - reads == RESERVED_WRITES | EVENT_WRITES


def test_restart(tmp_path):
    env = {k: v for k, v in os.environ.items() if not k.startswith("ESAA_")}
    env["PYTHONPATH"] = str(Path(__file__).resolve().parents[1] / "src")
    crash_script = """
import os
from esaa import cli,write_requests
save=write_requests._save
def crash(path,record):
    if record["state"]=="finished":
        os._exit(79)
    save(path,record)
write_requests._save=crash
raise SystemExit(cli.main())
"""

    def call(*args, crash=False, code=0):
        entry = ["-c", crash_script] if crash else ["-m", "esaa"]
        p = subprocess.run(
            [sys.executable, *entry, "--root", str(tmp_path), "--runner", "codex", "--recovery", *args],
            env=env,
            capture_output=True,
            text=True,
            timeout=60,
        )
        assert p.returncode == code, (p.stderr, p.stdout)
        if not crash:
            return json.loads(p.stderr if code else p.stdout)

    for name in ("bootstrap", "init"):
        call(name, "--request-id", name)
        assert call(name, "--request-id", name)["status"] == "already_committed"
    call("task", "create", "A", "--kind", "impl", "--title", "before")
    log = tmp_path / ".roadmap/activity.jsonl"
    args = ["task", "amend", "A", "--title", "after", "--request-id", "change"]
    call(*args, crash=True, code=79)
    before = log.read_bytes()
    assert call("state", "A")["task"]["title"] == "after"
    err = call(*args, code=1)
    assert err["error_code"] == "REQUEST_IN_DOUBT"
    assert not err["recovery"]["retryable"] and err["recovery"]["requires_human"]
    assert before == log.read_bytes()
    assert call("verify", "--full")["verify_status"] == "ok"


def test_plugin_lifecycle(contract_bundle, capsys):
    from test_ix35 import twice

    from esaa.service import ESAAService

    root = contract_bundle
    svc = ESAAService(root)
    svc.init()
    path = str(root / "sec-plug")
    twice(root, capsys, "new", "plugin", "new", "sec-plug", "--directory", path)
    twice(root, capsys, "install", "plugin", "install", path)
    for op in ("activate", "pause", "resume"):
        twice(root, capsys, op, "roadmap", op, "sec-plug", "--execution-id", "demo")
    twice(root, capsys, "update", "plugin", "update", path)
    twice(root, capsys, "deactivate", "roadmap", "deactivate", "sec-plug", "--execution-id", "demo")
    twice(root, capsys, "remove", "plugin", "remove", "sec-plug")
    assert svc.verify()["verify_status"] == "ok"


def test_owner_actions(tmp_path, repo_root, monkeypatch, capsys):
    from test_actor_registration import (
        _alias_auth,
        _bootstrap_auth,
        _copy_runtime,
        _key,
        _register_auth,
        _write_anchor,
    )
    from test_ix35 import twice

    from esaa.service import ESAAService
    from esaa.trust_root import make_pin

    root = tmp_path / "project"
    root.mkdir()
    _copy_runtime(root, repo_root)
    trust = tmp_path / "trust"
    trust.mkdir()
    monkeypatch.setenv("ESAA_TRUST_ROOT", str(trust))
    svc = ESAAService(root)
    svc.init(force=True, with_demo_tasks=True)
    owner, pub = _key()
    _, reviewer = _key()
    project = _write_anchor(root, pub)["fingerprint_sha256"]
    path = tmp_path / "authorization.json"

    def save(payload):
        path.write_text(json.dumps(payload))
        return str(path)

    twice(root, capsys, "trust", "actor", "trust-import", "--pin", save(make_pin(public_key_hex=pub)))
    twice(
        root,
        capsys,
        "bootstrap",
        "actor",
        "bootstrap",
        "--authorization",
        save(_bootstrap_auth(owner, pub, "ac" * 16)),
    )
    auth = _register_auth(owner, project, "ad" * 16, "reviewer-qa", "qa", reviewer)
    twice(
        root,
        capsys,
        "register",
        "actor",
        "register",
        "--actor-id",
        "reviewer-qa",
        "--role",
        "qa",
        "--scope",
        "review",
        "--actor-public-key",
        reviewer,
        "--authorization",
        save(auth),
    )
    alias = _alias_auth(owner, project, "ae" * 16, "reviewer-qa", "reviewer-alias")
    twice(
        root,
        capsys,
        "alias",
        "actor",
        "bind-alias",
        "--actor-id",
        "reviewer-qa",
        "--alias-id",
        "reviewer-alias",
        "--authorization",
        save(alias),
    )
    for receipt in (root / ".roadmap/write-requests").glob("*/receipt.json"):
        assert "signature_hex" not in receipt.read_text()
    assert svc.verify()["verify_status"] == "ok"


def test_maintenance(contract_bundle, capsys):
    from test_ix35 import twice

    from esaa.service import ESAAService

    root = contract_bundle
    svc = ESAAService(root)
    svc.init()
    svc.create_task("A", "impl", "A")
    twice(root, capsys, "chain", "chain", "init")
    twice(root, capsys, "contracts", "contract", "set")
    twice(root, capsys, "snapshot", "snapshot", "--before", "3")
    twice(root, capsys, "replay", "replay")
    twice(root, capsys, "effects", "effects", "recover")
    twice(root, capsys, "clear", "activity", "clear", "--force")
    assert svc.verify()["verify_status"] == "ok"


def test_contracts(tmp_path, capsys):
    from test_contract_migrate import _install_legacy, _workspace
    from test_ix35 import command, twice

    _workspace(tmp_path)
    _install_legacy(tmp_path)
    args = ["contract", "migrate", "--request-id", "migrate"]
    first = command(tmp_path, capsys, *args)
    assert first["status"] == "migrated"
    assert command(tmp_path, capsys, *args)["status"] == "already_committed"
    twice(tmp_path, capsys, "revert", "contract", "revert", "--from", first["backup_dir"])


def test_lessons_and_reject(contract_bundle, capsys):
    from test_ix35 import twice
    from test_lesson_curation import _lesson_report, _proposed_id, _service

    svc = _service(contract_bundle)
    for action in ("approve", "reject"):
        svc.submit(_lesson_report("ISS-" + action.upper(), rule="test " + action), actor="agent-impl")
        twice(contract_bundle, capsys, action, "lesson", action, _proposed_id(svc), "--reason", "test")
    twice(
        contract_bundle,
        capsys,
        "rejection",
        "reject",
        "T-A",
        "--error-code",
        "SCHEMA_INVALID",
        "--source-action",
        "complete",
        "--message",
        "test",
    )


def test_profile_and_metrics(tmp_path, capsys):
    from test_ix35 import twice
    from test_project_profile_onboarding import _answers

    from esaa.bootstrap import bootstrap_workspace
    from esaa.service import ESAAService

    root = tmp_path
    bootstrap_workspace(root)
    ESAAService(root).init(force=True, with_demo_tasks=True)
    twice(root, capsys, "onboard", "onboard", "--answers", str(_answers(root / "input.json")))
    payload = dict(
        task_id="T-1000",
        actor="agent-external",
        runner_id="codex-desktop-1",
        runner_kind="codex",
        model="test",
        command_surface="python -m esaa",
        started_at="2026-05-23T10:00:00Z",
        ended_at="2026-05-23T10:00:02.500Z",
        input_tokens=120,
        output_tokens=80,
        status="success",
        correlation_id="CID-CMM5",
    )
    (root / "metrics.json").write_text(json.dumps(payload))
    twice(root, capsys, "metrics", "runner", "metrics", "--file", str(root / "metrics.json"))


def test_inputs_and_config(tmp_path, capsys):
    import hashlib

    from test_ix35 import twice
    from test_verification_config import CONFIG

    from esaa.bootstrap import bootstrap_workspace
    from esaa.service import ESAAService

    root = tmp_path
    bootstrap_workspace(root)
    svc = ESAAService(root)
    svc.init()
    path = root / "config.json"
    path.write_text(json.dumps(CONFIG))
    twice(root, capsys, "checks", "verification", "enable", "--config", str(path))
    profile = root / "commands.yaml"
    profile.write_text("available_tools: [python]\n")
    twice(root, capsys, "register", "input", "commands", "register", str(profile))
    if os.name == "posix":
        svc.create_task("A", "impl", "A", resource_limits={"max_bytes_per_update": 1024})
        svc.claim_task("A", "agent-impl")
        (root / "src/a.bin").write_bytes(b"abc")
        twice(
            root,
            capsys,
            "binary",
            "input",
            "binary",
            "A",
            "src/a.bin",
            "--actor",
            "agent-impl",
            "--size",
            "3",
            "--sha256",
            hashlib.sha256(b"abc").hexdigest(),
        )


def test_store_and_scenario(contract_bundle, capsys):
    from test_ix35 import twice

    from esaa.service import ESAAService

    ESAAService(contract_bundle).init(force=True, with_demo_tasks=True)
    twice(contract_bundle, capsys, "repair", "store", "repair")
    twice(contract_bundle, capsys, "scenario", "scenario", "hotfix", "--current")


def test_incomplete_or_invalid_reservation(contract_bundle, capsys):
    from test_ix35 import command

    from esaa.service import ESAAService

    root = contract_bundle
    ESAAService(root).init()
    args = ["chain", "init", "--request-id", "anchor"]
    command(root, capsys, *args)
    log = root / ".roadmap/activity.jsonl"
    before = log.read_bytes()
    receipt = next((root / ".roadmap/write-requests").glob("*/receipt.json"))

    def blocked():
        err = command(root, capsys, *args, code=1)
        assert err["error_code"] == "REQUEST_IN_DOUBT"
        assert log.read_bytes() == before

    receipt.write_bytes(b"{")
    blocked()
    receipt.unlink()
    blocked()
    receipt.parent.rmdir()
    receipt.parent.write_bytes(b"invalid directory")
    blocked()
