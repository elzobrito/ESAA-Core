from test_agent_05 import query
from test_dispatch_next_command import workspace as workspace

from esaa.task_creation import lint_task


def test_lint(workspace, capsys):
    workspace.create_task(
        "T", "impl", "Title", description="Objective", outputs=["src/a"], acceptance_criteria=["tests pass"]
    )
    assert not query(workspace.root, capsys, "task", "lint", "T")["findings"]
    t = dict(
        task_id="T",
        task_kind="impl",
        targets=["missing"],
        depends_on=["T", "Z"],
        outputs={"files": [".roadmap/x"]},
        executable_checks=["not-installed"],
    )
    r = lint_task(workspace.root, "T", [], [t])
    assert not r["valid"]
    assert {"CYCLE", "REFERENCE", "UNKNOWN_TASK", "BOUNDARY_VIOLATION", "VERIFICATION_NOT_ENABLED"} <= {
        f["code"] for f in r["findings"]
    }
