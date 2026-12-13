from concurrent.futures import ThreadPoolExecutor

import pytest
from test_actor_registration import _activated, _transition_auth
from test_dispatch_next_command import workspace as workspace

from esaa.errors import ESAAError
from esaa.service import ESAAService
from esaa.snapshot import create_snapshot


def request(task="A"):
    return dict(request_id="once", activity_event=dict(task_id=task, action="claim", prior_status="todo"))


def test_race(workspace):
    workspace.create_task("A", "impl", "A")

    def submit(_):
        return ESAAService(workspace.root).submit(request(), "agent-impl")

    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(submit, range(2)))
    assert sorted(r["status"] for r in results) == ["accepted", "already_committed"]
    create_snapshot(workspace.root, before=3)
    assert submit(None)["events_appended"] == 0
    changed = request()
    changed["activity_event"]["notes"] = "changed"
    with pytest.raises(ESAAError, match="different content"):
        workspace.submit(changed, "agent-impl")
    assert workspace.verify()["verify_status"] == "ok"


def test_signed(tmp_path, repo_root):
    svc, k = _activated(tmp_path, repo_root)

    def send(n):
        auth = _transition_auth(k["spec"], k["project_id"], n * 16, "agent-spec", "T-1000", "claim")
        return svc.submit(request("T-1000"), "agent-spec", authorization=auth)

    send("d1")
    with pytest.raises(ESAAError):
        svc.submit(request("T-1000"), "agent-spec")
    assert send("d2")["status"] == "already_committed"


def test_effect(workspace, monkeypatch):
    workspace.create_task("A", "impl", "A", outputs=["src/a"])
    workspace.claim_task("A", "agent-impl")
    candidate = dict(
        request_id="write",
        activity_event=dict(
            task_id="A", prior_status="in_progress", action="complete", verification={"checks": ["test"]}
        ),
        file_updates=[dict(path="src/a", content="a")],
    )

    def fail(*args, **kwargs):
        raise OSError("interrupted")

    monkeypatch.setattr("esaa.submission.commit_file_plan", fail)
    with pytest.raises(OSError):
        workspace.submit(candidate, "agent-impl")
    assert workspace.submit(candidate, "agent-impl")["effects_status"] == "inspect"
    assert not (workspace.root / "src/a").exists()
