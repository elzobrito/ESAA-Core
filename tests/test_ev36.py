from test_dispatch_next_command import workspace as workspace
from test_verification_executor import ready
from test_verification_gate import attest

from esaa.queries import review_context
from esaa.review_evidence import evidence_map


def test_mixed(workspace):
    s = workspace
    s.create_task(
        "A", "impl", "Title", outputs=["src/a", "src/b"], acceptance_criteria=["one", "two", "three", "four"]
    )
    s.claim_task("A", "agent-impl")
    s.complete_task(
        "A",
        "agent-impl",
        ["AC1:file:src/a", "AC2:note:visual", "AC3:file:src/b", "AC3:run:fake", "legacy", "AC9:file:src/a"],
        file_updates=[dict(path="src/a", content="ok")],
    )
    r = review_context(s.root, "A", "agent-qa")
    assert r["coverage"] == dict(total=4, linked=1, needs_attention=["AC2", "AC3", "AC4"])
    assert r["unknown_criterion_links"] == ["AC9:file:src/a"]
    assert [c["gap"] for c in r["criteria"]] == [
        None,
        "declaration_only",
        "unresolved_reference",
        "manual_mapping_required",
    ]
    assert [c["evidence_to_inspect"] for c in r["criteria"]] == [["src/a"], [], [], []]
    assert s.dispatch_context("A", actor="agent-qa")["review_evidence"] == r


def test_execution(contract_bundle, monkeypatch):
    s, c = ready(contract_bundle)
    attest(s, c, monkeypatch)
    s.submit(c, actor="agent-impl")
    execution = review_context(s.root, "T-C", "agent-qa")["executed"]
    r = evidence_map(
        {"description": "Testar. Aceite: pytest verde"}, {"checks": ["AC1:run:unit"]}, [], execution
    )
    assert r["criteria"][0]["execution_id"] == execution["run_id"]
    assert r["coverage"]["linked"] == 1
