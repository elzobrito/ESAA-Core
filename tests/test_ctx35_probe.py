"""Black-box comparison of dispatch consumers. Use pytest -s for measurements."""

import json
import os
import subprocess
import sys


def test_dispatch_decisions(tmp_path):
    root = tmp_path / "probe"
    cli = [sys.executable, "-m", "esaa", "--root", str(root), "--runner", "codex"]
    env = os.environ.copy()
    for key in ("ESAA_AUTHORIZATION", "ESAA_TRUST_ROOT", "ESAA_LOG"):
        env.pop(key, None)

    def invoke(*args, data="", expected=0):
        run = subprocess.run([*cli, *args], input=data, text=True, capture_output=True, env=env, timeout=45)
        assert run.returncode == expected, run.stderr
        return json.loads(run.stderr if expected else run.stdout)

    invoke("bootstrap", "--profile", "public")
    invoke("init")
    invoke("task", "create", "A", "--kind", "impl", "--title", "A", "--output", "src/a")
    invoke("task", "create", "B", "--kind", "impl", "--title", "B", "--depends-on", "A")
    log = root / ".roadmap/activity.jsonl"
    target = root / "src/a"
    rows = []

    def probe(task, expected_args, blocked=False):
        before = log.read_bytes(), target.read_bytes() if target.exists() else None
        ctx = invoke("dispatch-context", task)
        argv = ctx.get("next_command_argv")
        conservative = False
        if argv:
            # Never execute arbitrary generated commands. Only replay the fixture action.
            action = ctx["expected_action"]
            assert action in ("claim", "complete")
            tail = argv[argv.index(action) :]
            assert tail[:4] == [action, task, "--actor", "agent-impl"]
            assert expected_args is not None
            admission = ctx.get("admission", {})
            conservative = (
                admission.get("status") == "ready"
                if admission
                else not ctx["task"]["depends_on"] and not ctx.get("missing_inputs")
            )
            if action == "claim":
                assert tail == expected_args
            else:
                assert len(tail) == 8 and tail[4] == "--check" and tail[6:] == ["--file-updates", "-"]
            assert "--if-context" in argv
            result = invoke(
                "--if-context",
                ctx["admission"]["context_token"],
                *tail,
                "--dry-run",
                data=ctx.get("example_stdin", ""),
                expected=int(blocked),
            )
            outcome = result.get("error_code", result.get("status"))
        else:
            outcome = "abstain"
        if expected_args:
            oracle = invoke(*expected_args, "--dry-run", expected=int(blocked))
            assert oracle.get("error_code", oracle.get("status")) == (
                "DEPENDENCY_NOT_DONE" if blocked else "dry_run"
            )
        if ctx["task"]["status"] in ("review", "done"):
            assert not argv and not ctx.get("next_command")
        assert before == (log.read_bytes(), target.read_bytes() if target.exists() else None)
        rows.append((task, ctx["task"]["status"], outcome, outcome if conservative else "abstain"))
        return ctx

    claim = ["claim", "A", "--actor", "agent-impl"]
    other = ["claim", "B", "--actor", "agent-impl"]
    first = probe("B", other, blocked=True)
    probe("A", claim)
    invoke(*claim)
    probe("A", ["complete", "A", "--actor", "agent-impl", "--check", "fixture"])
    invoke(
        "complete",
        "A",
        "--actor",
        "agent-impl",
        "--check",
        "fixture",
        "--file-updates",
        "-",
        data=json.dumps([{"path": "src/a", "content": "x"}]),
    )
    probe("A", None)
    invoke("review", "A", "--actor", "agent-qa", "--decision", "approve")
    probe("A", None)
    last = probe("B", other)
    assert first["next_command_argv"] is None and last["next_command_argv"]
    assert rows[0][-2:] == ("abstain", "abstain") and rows[-1][-2:] == ("dry_run", "dry_run")
    changed = sorted(k for k in first.keys() | last.keys() if first.get(k) != last.get(k))
    print(json.dumps({"rows": rows, "changed": changed}))
    assert invoke("verify", "--full")["verify_status"] == "ok"
