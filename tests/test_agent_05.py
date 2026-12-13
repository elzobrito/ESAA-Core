import json

from test_actor_registration import _activated
from test_dispatch_next_command import workspace as workspace

from esaa.cli import main


def query(root, capsys, *cmd):
    assert main(["--root", str(root), *cmd]) == 0
    return json.loads(capsys.readouterr().out)


def test_caps(workspace, capsys):
    root = workspace.root
    caps = query(root, capsys, "capabilities")
    assert caps["identity_mode"] == "declared" and not caps["verification_enabled"]
    assert "verification run" in caps["installed"] and caps["authorization"] == "unknown"
    assert query(root / "absent", capsys, "capabilities")["status"] == "blocked"
    assert not (root / "absent").exists()


def test_signed(tmp_path, repo_root, capsys):
    svc, _ = _activated(tmp_path, repo_root)
    assert query(svc.root, capsys, "capabilities")["identity_mode"] == "signed"
