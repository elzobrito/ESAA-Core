from test_agent_05 import query
from test_dispatch_next_command import workspace as workspace

from esaa.store import parse_event_store


def test_current_delivery_only(workspace, capsys):
    s = workspace
    s.create_task(
        "A", "impl", "API", description="Check response. Aceite: returns 401", outputs=["src/a", "src/b"]
    )
    s.claim_task("A", "agent-impl")

    def complete(path):
        data = s.root / "updates.json"
        data.write_text('[{"path":"' + path + '","content":"ok"}]')
        query(
            s.root,
            capsys,
            "complete",
            "A",
            "--actor",
            "agent-impl",
            "--check",
            "AC1:file:src/a",
            "--file-updates",
            str(data),
        )

    def review():
        return query(s.root, capsys, "review-context", "A", "--actor", "agent-qa")

    complete("src/a")
    assert review()["coverage"]["linked"] == 1
    s.review_task("A", "agent-qa", "request_changes")
    complete("src/b")
    assert review()["criteria"][0]["gap"] == "unresolved_reference"


def test_damaged_artifact(workspace, capsys):
    s = workspace
    s.create_task("A", "impl", "API", outputs=["src/a"], acceptance_criteria=["test"])
    s.claim_task("A", "agent-impl")
    s.complete_task("A", "agent-impl", ["AC1:file:src/a"], file_updates=[dict(path="src/a", content="x")])
    write = next(e for e in parse_event_store(s.root) if e["action"] == "orchestrator.file.write")
    (s.root / write["payload"]["effects"][0]["artifact_path"]).write_text("{}")
    result = query(s.root, capsys, "review-context", "A", "--actor", "agent-qa")
    assert result["coverage"]["linked"] == 0 and result["criteria"][0]["gap"] == "unresolved_reference"
    assert result["decision_required"] and "decision" not in result
