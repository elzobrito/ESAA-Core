import json
from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest
from test_dispatch_next_command import workspace as workspace
from test_task_set_resource_limits import _boot
from test_verification_executor import ready

from esaa.cli import main
from esaa.errors import ESAAError
from esaa.service import ESAAService
from esaa.write_requests import execute_once


def command(root, capsys, *args, code=0):
    rc = main(["--root", str(root), "--runner", "human-terminal", "--recovery", *args])
    streams = capsys.readouterr()
    assert rc == code, (streams.out, streams.err)
    return json.loads(streams.err if code == 1 else streams.out)


def twice(root, capsys, key, *args):
    cmd = [*args, "--request-id", key]
    command(root, capsys, *cmd)
    log = root / ".roadmap/activity.jsonl"
    before = log.read_bytes()
    receipt = command(root, capsys, *cmd)
    assert receipt["status"] == "already_committed" and receipt["events_appended"] == 0
    assert before == log.read_bytes()
    return receipt


def test_lifecycle(tmp_path, capsys):
    _boot(tmp_path)
    svc = ESAAService(tmp_path)
    svc.create_task("A", "impl", "Title")
    twice(tmp_path, capsys, "a", "task", "amend", "A", "--title", "Changed")
    svc.claim_task("A", "agent-impl")
    twice(
        tmp_path,
        capsys,
        "l",
        "task",
        "set-limits",
        "A",
        "--max-file-bytes",
        "2048",
        "--reason",
        "test",
        "--authorized-by",
        "operator",
    )
    twice(tmp_path, capsys, "r", "task", "release", "A", "--reason", "restart")
    assert svc.task_state("A")["task"]["status"] == "todo"


def test_issues(workspace, capsys):
    s = workspace
    s.create_task("A", "impl", "Title")
    s.claim_task("A", "agent-impl")
    s.complete_task("A", "agent-impl", ["test"])
    s.review_task("A", "agent-qa", "approve")
    twice(
        s.root,
        capsys,
        "i",
        "issue",
        "report",
        "A",
        "--actor",
        "agent-impl",
        "--issue-id",
        "ISS-1",
        "--severity",
        "low",
        "--title",
        "issue",
        "--symptom",
        "s",
        "--repro-step",
        "x",
    )
    twice(
        s.root,
        capsys,
        "h",
        "hotfix",
        "create",
        "--issue-id",
        "ISS-1",
        "--fixes",
        "A",
        "--scope-patch",
        "src/a.py",
    )
    twice(s.root, capsys, "r", "issue", "resolve", "--issue-id", "ISS-1")
    assert s.verify()["verify_status"] == "ok"


@pytest.mark.parametrize("passed", [True, False])
def test_run_once(contract_bundle, monkeypatch, capsys, passed):
    svc, candidate = ready(contract_bundle)
    calls = []

    def execute(c, files):
        calls.append(c["id"])
        return dict(
            id=c["id"],
            image=c["image"],
            status="passed" if passed else "failed",
            stdout="ok",
            stderr="",
            exit_code=int(not passed),
        )

    monkeypatch.setattr("esaa.verification_executor.execute_check", execute)
    path = svc.root / "candidate.json"
    path.write_text(json.dumps(candidate))
    args = [
        "verification",
        "run",
        "T-C",
        "--actor",
        "agent-impl",
        "--candidate",
        str(path),
        "--request-id",
        "v",
    ]
    first = command(svc.root, capsys, *args, code=0 if passed else 2)
    assert first == command(svc.root, capsys, *args, code=0 if passed else 2)
    candidate["file_updates"][0]["content"] = "different"
    path.write_text(json.dumps(candidate))
    assert command(svc.root, capsys, *args, code=1)["error_code"] == "REQUEST_CONFLICT"
    assert calls == ["unit"]


def test_interruption_and_race(tmp_path):
    started = Event()
    finish = Event()
    calls = []

    def effect():
        calls.append(1)
        started.set()
        assert finish.wait(10)
        raise OSError("lost result")

    def send():
        return execute_once(tmp_path, "run", "test", {}, effect)

    with ThreadPoolExecutor(2) as pool:
        first = pool.submit(send)
        assert started.wait(10)
        try:
            with pytest.raises(ESAAError) as exc:
                send()
            assert exc.value.code == "REQUEST_IN_DOUBT"
        finally:
            finish.set()
        with pytest.raises(OSError):
            first.result()
    with pytest.raises(ESAAError) as exc:
        send()
    assert exc.value.code == "REQUEST_IN_DOUBT" and calls == [1]


def test_batch(workspace, capsys):
    root = workspace.root
    inbox = root / ".roadmap/inbox"
    inbox.mkdir(exist_ok=True)

    def add(t):
        workspace.create_task(t, "impl", t)
        path = inbox / f"agent-impl__{t}.json"
        path.write_text(json.dumps(dict(activity_event=dict(task_id=t, action="claim", prior_status="todo"))))
        return path

    add("A")
    args = ["process", "--request-id", "batch"]
    assert command(root, capsys, *args)["accepted"] == 1
    other = add("B")
    assert command(root, capsys, *args)["status"] == "already_committed"
    assert other.exists() and workspace.task_state("B")["task"]["status"] == "todo"
    assert command(root, capsys, "process", "--request-id", "next")["accepted"] == 1


def test_service_and_corrupt_receipt(workspace):
    s = workspace
    s.create_task("A", "impl", "Before")

    def write():
        return s.write_once("amend_task", "unique", task_id="A", title="After")

    write()
    assert write()["status"] == "already_committed"
    path = next((s.root / ".roadmap/write-requests").glob("*/receipt.json"))
    path.write_text("{}")
    with pytest.raises(ESAAError) as e:
        write()
    assert e.value.code == "REQUEST_IN_DOUBT"
    with pytest.raises(ESAAError):
        s.write_once("task_state", "read", task_id="A")


def test_dry_run_and_symlink(workspace, capsys, tmp_path):
    root = workspace.root
    workspace.create_task("A", "impl", "Before")
    cmd = ["task", "amend", "A", "--title", "After", "--request-id", "one"]
    command(root, capsys, *cmd, "--dry-run")
    directory = root / ".roadmap/write-requests"
    assert not directory.exists()
    directory.symlink_to(tmp_path, target_is_directory=True)
    err = command(root, capsys, *cmd, code=1)
    assert err["error_code"] == "REQUEST_IN_DOUBT" and err["recovery"]["requires_human"]
    assert workspace.task_state("A")["task"]["title"] == "Before"


def test_keyed_run_and_projection(workspace, capsys):
    workspace.create_task("A", "impl", "A")
    twice(workspace.root, capsys, "r", "run", "--steps", "1")
    twice(workspace.root, capsys, "p", "project")
    assert workspace.verify()["verify_status"] == "ok"


def test_private_input_and_invalid_key(tmp_path):
    def write(key):
        return execute_once(
            tmp_path, "onboard", key, {"answers": {"private": "do not log"}}, lambda: dict(status="ok")
        )

    with pytest.raises(ESAAError):
        write("../invalid")
    write("my-request")
    data = next(tmp_path.glob(".roadmap/write-requests/*/receipt.json")).read_text()
    assert "do not log" not in data and "my-request" not in data
