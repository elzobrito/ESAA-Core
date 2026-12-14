import hashlib
import shutil
import subprocess

import pytest
from test_dispatch_next_command import workspace as workspace

from esaa.git_provenance import attach_delivery, git_observation
from esaa.store import parse_event_store


@pytest.mark.skipif(not shutil.which("git"), reason="requires git")
def test_git(tmp_path, monkeypatch):
    def git(*args):
        return subprocess.check_output(["git", *args], cwd=tmp_path).decode().strip()

    assert git_observation(tmp_path)["status"] == "no_repository"
    git("init", "-q")
    assert git_observation(tmp_path)["status"] == "unborn"
    f = tmp_path / "a"
    f.write_text("a")
    git("add", "a")
    git("-c", "user.name=test", "-c", "user.email=test@example.org", "commit", "-qm", "base")
    assert git_observation(tmp_path) == dict(
        status="observed", dirty=False, base_commit=git("rev-parse", "HEAD")
    )
    f.write_text("b")
    assert git_observation(tmp_path)["dirty"]
    git("add", "a")
    assert git_observation(tmp_path)["dirty"]
    git("reset", "--hard", "HEAD")
    (tmp_path / "untracked").touch()
    assert git_observation(tmp_path)["dirty"]
    monkeypatch.setenv("PATH", "")
    assert git_observation(tmp_path)["dirty"] is None


def test_delivery(workspace):
    s = workspace
    s.create_task("A", "impl", "Title", outputs=["src/a", "src/b"], request_id="a")
    s.claim_task("A", "agent-impl", request_id="b")
    args = dict(file_updates=[dict(path="src/a", content="ç")])
    log = s.root / ".roadmap/activity.jsonl"
    before = log.read_bytes()
    s.complete_task("A", "agent-impl", ["unit"], dry_run=True, **args)
    assert log.read_bytes() == before and not (s.root / "src/a").exists()
    s.complete_task("A", "agent-impl", ["unit"], request_id="c", **args)
    events = parse_event_store(s.root)
    e = next(e for e in events if e["action"] == "complete")
    a, b = e["delivery"]["outputs"]
    assert a["sha256"] == hashlib.sha256("ç".encode()).hexdigest()
    assert b["status"] == "missing" and b["source"] == "no_effect"
    assert s.verify()["verify_status"] == "ok"


def test_no_write_and_binary(tmp_path):
    (tmp_path / "a").write_bytes(b"abc")
    e = dict(action="complete")
    task = {"outputs": {"files": ["a", "../unsafe", "b"]}}
    attach_delivery(tmp_path, e, task, [])
    assert [x["status"] for x in e["delivery"]["outputs"]] == ["observed", "unavailable", "missing"]
    attach_delivery(tmp_path, e, task, [dict(path="b", after_sha256="f" * 64, encoding="binary")])
    assert e["delivery"]["outputs"][0]["sha256"] == "f" * 64


def test_batch(workspace):
    for name in ("A", "B"):
        workspace.create_task(name, "impl", name, outputs=["src/" + name], request_id="create-" + name)
    workspace.run(steps=2, parallel=2)
    rows = [e for e in parse_event_store(workspace.root) if e["action"] == "complete"]
    assert len(rows) == 2
    for e in rows:
        output = e["delivery"]["outputs"][0]
        assert output["path"] == "src/" + e["payload"]["task_id"]
        assert output["sha256"] == hashlib.sha256((workspace.root / output["path"]).read_bytes()).hexdigest()
