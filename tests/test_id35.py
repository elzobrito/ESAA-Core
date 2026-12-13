from concurrent.futures import ThreadPoolExecutor

import pytest
from test_dispatch_next_command import workspace as workspace

from esaa.errors import ESAAError
from esaa.service import ESAAService


def test_creation_race(workspace):
    s = workspace
    log = s.root / ".roadmap/activity.jsonl"
    before = log.read_bytes()

    def create(dry):
        return ESAAService(s.root).create_task("A", "impl", "test", request_id="new", dry_run=dry)

    create(True)
    assert before == log.read_bytes()
    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(create, [False, False]))
    assert sum(r["events_appended"] for r in results) == 1
    assert sum(r.get("status") == "already_committed" for r in results) == 1
    after = log.read_bytes()
    with pytest.raises(ESAAError) as e:
        s.create_task("B", "impl", "test", request_id="new")
    assert e.value.code == "REQUEST_CONFLICT"
    assert after == log.read_bytes() and s.verify()["verify_status"] == "ok"


def test_guard_on_new_write_only(workspace):
    s = workspace
    s.create_task("A", "impl", "A")
    ctx = s.dispatch_context("A", actor="agent-impl")
    payload = dict(activity_event=dict(action="claim", task_id="A", prior_status="todo"))

    def send(key):
        return s.submit(payload, "agent-impl", if_context=ctx["admission"]["context_token"], request_id=key)

    assert send("once")["status"] == "accepted"
    log = s.root / ".roadmap/activity.jsonl"
    before = log.read_bytes()
    assert send("once")["status"] == "already_committed"
    with pytest.raises(ESAAError) as e:
        send("new")
    assert e.value.code == "STALE_STATE_HASH"
    payload["request_id"] = "other"
    with pytest.raises(ESAAError) as e:
        send("once")
    assert e.value.code == "REQUEST_CONFLICT"
    assert before == log.read_bytes()


def test_retries_after_done(workspace, monkeypatch):
    s = workspace
    s.create_task("A", "impl", "A", outputs=["src/a"])

    def claim():
        return s.claim_task("A", "agent-impl", request_id="c")

    def complete(content="one"):
        return s.complete_task(
            "A", "agent-impl", ["test"], file_updates=[dict(path="src/a", content=content)], request_id="d"
        )

    def review():
        return s.review_task("A", "agent-qa", "approve", request_id="r")

    for send in [claim, complete, review]:
        assert send()["status"] == "accepted"
    monkeypatch.setattr(
        "esaa.task_admin.play_transition_message", lambda *a: pytest.fail("duplicate notification")
    )
    log = s.root / ".roadmap/activity.jsonl"
    before = log.read_bytes()
    (s.root / "src/a").write_text("later")
    for send in [claim, complete, review]:
        r = send()
        assert r["status"] == "already_committed" and r["events_appended"] == r["files_written"] == 0
    with pytest.raises(ESAAError) as e:
        complete("two")
    assert e.value.code == "REQUEST_CONFLICT"
    assert log.read_bytes() == before and (s.root / "src/a").read_text() == "later"


@pytest.mark.parametrize("key", ["", "a b", "a" * 129])
def test_invalid_key(workspace, key):
    with pytest.raises(ESAAError, match="invalid request_id"):
        workspace.create_task("A", "impl", "test", request_id=key)


def test_conflict_before_plugin_admission(workspace):
    import json

    from test_plugin_loader import _make_roadmap, _task

    s = workspace
    (s.root / ".roadmap/roadmap.opt.json").write_text(
        json.dumps(_make_roadmap([_task("OPT-1"), _task("OPT-2")]))
    )
    assert s.claim_task("OPT-1", "agent-spec", request_id="x")["events_appended_total"] == 2
    log = s.root / ".roadmap/activity.jsonl"
    before = log.read_bytes()
    with pytest.raises(ESAAError) as e:
        s.claim_task("OPT-2", "agent-spec", request_id="x")
    assert e.value.code == "REQUEST_CONFLICT" and log.read_bytes() == before
