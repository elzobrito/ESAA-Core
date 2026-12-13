import subprocess

import pytest
from test_agent_05 import query
from test_dispatch_next_command import workspace as workspace
from test_verification_executor import ready

from esaa import diagnostics as d


def test_dependencies(workspace, capsys, monkeypatch):
    monkeypatch.setattr(d.shutil, "which", lambda _: None)
    for name, deps in [("T-A", []), ("T-B", ["T-A"])]:
        workspace.create_task(name, task_kind="impl", title=name, depends_on=deps)
    r = query(workspace.root, capsys, "doctor", "--task-id", "T-B")
    assert r["operations"]["submit"]["reason"] == "DEPENDENCY_NOT_DONE"
    assert r["dependencies"][0]["observed"] == "todo"
    assert r["operations"]["verification run"]["reasons"] == ["VERIFICATION_NOT_ENABLED", "DOCKER_MISSING"]
    assert not r["operations"]["dispatch-context"]["blocked"]


@pytest.mark.parametrize(
    "failure", ["DOCKER_DAEMON_UNAVAILABLE", "DOCKER_IMAGE_UNAVAILABLE", "DOCKER_PROBE_TIMEOUT", None]
)
def test_docker(contract_bundle, capsys, monkeypatch, failure):
    ready(contract_bundle)
    calls = []

    def run(args, **kw):
        calls.append(args[1])
        assert 0 < kw["timeout"] <= 3 and kw["stderr"] == kw["stdout"] == subprocess.DEVNULL
        if failure == "DOCKER_PROBE_TIMEOUT":
            raise subprocess.TimeoutExpired(args, 3)
        failed = failure == (
            "DOCKER_DAEMON_UNAVAILABLE" if args[1] == "version" else "DOCKER_IMAGE_UNAVAILABLE"
        )
        return subprocess.CompletedProcess(args, int(failed), stderr="private")

    monkeypatch.setattr(d.shutil, "which", lambda _: "docker")
    monkeypatch.setattr(d.subprocess, "run", run)
    args = ["--recovery", "doctor", "--task-id", "T-C", "--actor", "agent-impl"]
    assert query(contract_bundle, capsys, *args)["docker"]["daemon"] == "not_checked"
    assert calls == []
    r = query(contract_bundle, capsys, *args, "--probe-docker")
    assert calls == (
        ["version"]
        if failure in {"DOCKER_DAEMON_UNAVAILABLE", "DOCKER_PROBE_TIMEOUT"}
        else ["version", "image"]
    )
    assert "private" not in str(r)
    assert r["operations"]["verification run"]["reason"] == failure
    if failure:
        assert r["findings"][-1]["recovery"]["category"] == "environment"
    else:
        assert set(r["docker"]["images"].values()) == {"available"}
