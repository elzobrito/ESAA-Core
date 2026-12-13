import json

from test_agent_05 import query
from test_dispatch_next_command import workspace as workspace


def test_details(workspace, capsys):
    workspace.create_task("T", "impl", "Task")
    workspace.claim_task("T", "agent-impl")

    def read(*args):
        return query(workspace.root, capsys, "dispatch-context", "T", *args)

    full = read()
    for level in ["minimal", "operational", "diagnostic", "full"]:
        r = read("--detail", level, "--known-schema", "invalid")
        for k in [
            "expected_action",
            "allowed_actions",
            "boundaries",
            "task",
            "lessons",
            "missing_inputs",
            "schema_slice",
        ]:
            assert r[k] == full[k]
    cached = read("--detail", "minimal", "--known-schema", r["schema_sha256"])
    assert "schema_slice" not in cached
    print("full, cached characters", len(json.dumps(full)), len(json.dumps(cached)))
    assert len(json.dumps(cached)) < len(json.dumps(full))
