from test_actor_registration import _activated
from test_agent_05 import query
from test_dispatch_next_command import workspace as workspace


def test_read_only(workspace, capsys):
    root = workspace.root

    def doctor():
        before = {p: p.read_bytes() for p in root.rglob("*") if p.is_file()}
        r = query(root, capsys, "doctor")
        assert before == {p: p.read_bytes() for p in root.rglob("*") if p.is_file()}
        return r

    assert doctor()["status"] == "ok"
    (root / ".roadmap/roadmap.json").write_text("{}")
    assert doctor()["operations"]["submit"]["reason"] == "PROJECTION_DRIFT"
    (root / ".roadmap/AGENT_CONTRACT.yaml").unlink()
    assert doctor()["status"] == "blocked"


def test_trust(tmp_path, repo_root, capsys, monkeypatch):
    svc, _ = _activated(tmp_path, repo_root)
    monkeypatch.delenv("ESAA_TRUST_ROOT")
    assert query(svc.root, capsys, "doctor")["operations"]["submit"]["reason"] == "BLOCKED_ENVIRONMENT"
