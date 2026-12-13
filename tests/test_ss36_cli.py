import json

from test_agent_05 import query
from test_dispatch_next_command import workspace as workspace

from esaa.cli import main


def test_amend_before_claim(workspace, capsys):
    root = workspace.root
    workspace.create_task("A", "impl", "Corrigir API")
    (root / ".roadmap/RUNTIME_POLICY.yaml").write_text("task_readiness: strict\n")
    log = root / ".roadmap/activity.jsonl"
    before = log.read_bytes()
    result = query(root, capsys, "--recovery", "task", "lint", "A")
    assert not result["valid"]
    assert all(g["recovery"]["category"] != "unknown" for g in result["readiness"]["findings"])
    code = "TASK_NOT_SELF_CONTAINED"
    assert query(root, capsys, "doctor", "--task-id", "A")["operations"]["submit"]["reason"] == code
    assert (
        query(root, capsys, "capabilities", "--actor", "agent-impl", "--task-id", "A")["error_code"] == code
    )
    assert main(["--root", str(root), "--recovery", "claim", "A", "--actor", "agent-impl"]) != 0
    failure = json.loads(capsys.readouterr().err)
    assert failure["error_code"] == code
    assert failure["recovery"]["operation"] == "task lint"
    assert before == log.read_bytes()
    query(
        root,
        capsys,
        "task",
        "amend",
        "A",
        "--description",
        "Recusar sessão inválida. Aceite: GET /me retorna 401 sem token",
        "--output",
        "src/api.py",
    )
    assert query(root, capsys, "task", "lint", "A")["readiness"]["sufficient"]
    assert query(root, capsys, "eligible")["eligible_count"] == 1
    assert query(root, capsys, "claim", "A", "--actor", "agent-impl")["status"] == "accepted"


def test_advisory(workspace, capsys):
    workspace.create_task("A", "qa", "Testar")
    r = query(workspace.root, capsys, "task", "lint", "A")
    assert not r["readiness"]["sufficient"] and r["valid"]
    assert query(workspace.root, capsys, "claim", "A", "--actor", "agent-qa")["status"] == "accepted"
