"""Use standalone mode to emit benchmark samples from a disposable workspace."""

import json
import os
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from esaa.context_cache import ContextSession


def sample(root):
    env = {k: v for k, v in os.environ.items() if not k.startswith("ESAA_")}
    env["PYTHONPATH"] = str(Path(__file__).resolve().parents[1] / "src")
    base = [sys.executable, "-m", "esaa", "--root", str(root), "--runner", "codex"]
    log = root / ".roadmap/activity.jsonl"
    session = ContextSession()
    rows = []

    def run(argv, payload=None):
        result = subprocess.run(
            argv,
            input=json.dumps(payload) if payload else "",
            capture_output=True,
            text=True,
            env=env,
            timeout=60,
        )
        assert result.returncode == 0, result.stderr
        return result.stdout

    def context(task, actor, candidate=None):
        args = [*base, "dispatch-context", task, "--actor", actor]
        if candidate:
            args.extend(["--candidate", "-"])
        before = log.read_bytes()
        compact = run(args, candidate)
        plain = json.loads(compact)
        legacy = json.dumps(plain, ensure_ascii=True, indent=2) + "\n"
        flags = session.options()
        cached = run([*args, *flags], candidate)
        wire = json.loads(cached)
        assert session.accept(wire) == plain
        assert before == log.read_bytes()
        rows.append(
            dict(
                task=task,
                action=plain["expected_action"],
                hit="context_ref" in wire,
                legacy=legacy,
                compact=compact,
                cached=cached,
                flags=" ".join(flags),
            )
        )
        return plain

    run([*base, "bootstrap", "--profile", "public"])
    run([*base, "init"])
    for task in ("A", "B"):
        path = f"src/{task}.txt"
        run(
            [
                *base,
                "task",
                "create",
                task,
                "--kind",
                "impl",
                "--title",
                "Validar relatório",
                "--output",
                path,
            ]
        )
        ctx = context(task, "agent-impl")
        run(ctx["next_command_argv"])
        assert context(task, "agent-impl")["missing_inputs"]
        candidate = dict(
            activity_event=dict(
                task_id=task, action="complete", prior_status="in_progress", verification={"checks": ["unit"]}
            ),
            file_updates=[dict(path=path, content="ok")],
        )
        ctx = context(task, "agent-impl", candidate)
        assert ctx["ready_to_submit"]
        run(ctx["next_command_argv"], candidate)
        assert (root / path).read_text() == "ok"
        pending = context(task, "agent-qa")
        assert pending["decision_required"] and not pending["next_command_argv"]
        decision = dict(
            activity_event=dict(
                task_id=task, action="review", prior_status="review", decision="approve", tasks=[task]
            )
        )
        ctx = context(task, "agent-qa", decision)
        run(ctx["next_command_argv"], decision)
        assert json.loads(run([*base, "state", task]))["task"]["status"] == "done"
    assert json.loads(run([*base, "verify", "--full"]))["verify_status"] == "ok"
    return rows


def test_context_roundtrip(tmp_path):
    rows = sample(tmp_path)
    assert sum(r["hit"] for r in rows) >= 4
    assert all(len(r["compact"]) < len(r["legacy"]) for r in rows)
    assert sum(len(r["flags"]) + len(r["cached"]) for r in rows) < sum(len(r["compact"]) for r in rows)


if __name__ == "__main__":
    with TemporaryDirectory() as tmp:
        print(json.dumps(sample(Path(tmp))))
