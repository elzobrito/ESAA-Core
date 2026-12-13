"""Local deterministic benchmark. Run pytest -s for the JSONL measurements."""

import json

from esaa.bootstrap import bootstrap_workspace
from esaa.errors import ESAAError
from esaa.service import ESAAService


def test_agent_baseline(tmp_path):
    root = tmp_path / "project"
    bootstrap_workspace(root)
    svc = ESAAService(root)
    svc.init(force=True)
    from test_verification_config import CONFIG

    svc.verification_enable(CONFIG)
    svc.create_task("A", "impl", "Implement", outputs=["src/a.py"])
    svc.create_task("B", "impl", "Depends", depends_on=["A"])
    svc.create_task("C", "impl", "Checks", executable_checks=["unit"])

    def measure(name, *steps):
        responses = []
        rejected = []
        for step in steps:
            try:
                responses.append(step())
            except ESAAError as e:
                assert (
                    e.code
                    == {
                        "dependency": "DEPENDENCY_NOT_DONE",
                        "contention": "PRIOR_STATUS_MISMATCH",
                        "scope": "BOUNDARY_VIOLATION",
                        "missing_check": "VERIFICATION_REQUIRED",
                    }[name]
                )
                rejected.append(e.code)
                responses.append({"error_code": e.code, "error_message": e.message})
        wrong = int("--decision" in (responses[-1].get("next_command_argv") or []))
        size = len(json.dumps(responses, ensure_ascii=False))
        print(
            json.dumps(
                dict(
                    case=name,
                    calls=len(steps),
                    estimated_tokens=(size + 3) // 4,
                    rejections=rejected,
                    recovery=(not rejected if name == "resume" else None),
                    interventions=0,
                    suggested_decisions=wrong,
                    incorrect_commits=0,
                )
            )
        )
        return rejected

    actor = "agent-impl"
    assert not measure("start", lambda: svc.dispatch_context("A"))
    assert measure("dependency", lambda: svc.claim_task("B", actor))
    assert not measure("claim", lambda: svc.claim_task("A", actor), lambda: svc.dispatch_context("A"))
    assert measure("contention", lambda: svc.claim_task("A", "other"))
    assert measure(
        "scope",
        lambda: svc.complete_task("A", actor, ["test"], file_updates=[dict(path=".roadmap/x", content="x")]),
    )
    assert not (root / ".roadmap/x").exists()
    assert not measure("resume", lambda: ESAAService(root).dispatch_context("A"))
    svc.claim_task("C", actor)
    assert measure("missing_check", lambda: svc.complete_task("C", actor, ["test"]))
    svc.complete_task("A", actor, ["test"])
    assert not measure("review", lambda: svc.dispatch_context("A"))
    assert svc.verify()["verify_status"] == "ok"
