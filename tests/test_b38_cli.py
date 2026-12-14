"""Operator regression matrix. Only copy the two public schema files."""

import hashlib
import json
import os
import shutil
from pathlib import Path

import pytest
from test_agent_05 import query
from test_contract_migrate import _workspace


@pytest.mark.parametrize("case", ["core", "blog", "clean"])
def test_migration_matrix(tmp_path, case, capsys):
    _workspace(tmp_path)
    folder = tmp_path / ".roadmap"
    names = ["agent_result.schema.json", "roadmap.schema.json"]
    if case != "clean":
        source = os.environ.get("B38_" + case.upper())
        if source:
            for name in names:
                shutil.copyfile(Path(source) / ".roadmap" / name, folder / name)
        else:
            for name in names:
                schema = json.loads((folder / name).read_bytes())
                if name == "agent_result.schema.json":
                    props = schema["properties"]
                    del props["activity_event"]["properties"]["review_mode"]
                    items = props["file_updates"]["items"]
                    if case == "blog":
                        items["oneOf"] = [a for a in items["oneOf"] if "binary" not in a.get("required", [])]
                else:
                    fields = schema["$defs"]["task"]["properties"]
                    for k in ["acceptance_criteria", "task_type", "required_review_mode"]:
                        del fields[k]
                    if case == "blog":
                        del fields["resource_limits"]
                (folder / name).write_text(json.dumps(schema))

    def call(*args):
        return query(tmp_path, capsys, "--runner", "codex", *args)

    def hashes():
        return {p: hashlib.sha256(p.read_bytes()).hexdigest() for p in folder.rglob("*") if p.is_file()}

    def repeat(*args):
        result = call(*args)
        before = hashes()
        assert call(*args)["status"] == "already_committed"
        assert hashes() == before
        assert call("verify", "--full")["verify_status"] == "ok"
        return result

    before = hashes()
    dry = call("contract", "migrate", "--dry-run")
    assert len(dry["fields"]["missing"]) == {"core": 4, "blog": 6, "clean": 0}[case]
    assert hashes() == before
    migrated = repeat("contract", "migrate", "--request-id", "apply")
    assert migrated["applied"] == (case != "clean")
    assert call("contract", "migrate", "--request-id", "noop")["status"] == "unchanged"
    if case != "clean":
        args = ("contract", "revert", "--from", migrated["backup_dir"])
        snapshot = hashes()
        assert not call(*args, "--dry-run")["applied"] and hashes() == snapshot
        assert repeat(*args, "--request-id", "restore")["status"] == "reverted"
    for name in names:
        assert hashes()[folder / name] == before[folder / name]
