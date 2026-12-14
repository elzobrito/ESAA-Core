import hashlib

from test_dispatch_next_command import workspace as workspace

from esaa.queries import review_context
from esaa.review_evidence import delivery_integrity
from esaa.store import parse_event_store


def test_sources(workspace):
    s = workspace
    s.create_task(
        "A", "impl", "Task", acceptance_criteria=["works"], outputs=["src/a", "src/b"], request_id="a"
    )
    s.claim_task("A", "agent-impl", request_id="b")
    s.complete_task(
        "A", "agent-impl", ["AC1:file:src/a"], file_updates=[dict(path="src/a", content="ok")], request_id="c"
    )

    def inspect():
        r = review_context(s.root, "A", "agent-qa")
        assert r["executed"] is None and "decision" not in r
        assert r["delivery"]["outputs"][1]["integrity"] == "no_effect"
        return r["criteria"][0]["evidence"][0]

    file = s.root / "src/a"
    assert inspect()["checkout_matches"]
    file.write_bytes(b"diff")
    assert not inspect()["checkout_matches"] and inspect()["source"] == "artifact"
    file.unlink()
    assert inspect()["observed_sha256"] is None
    effect = next(e for e in parse_event_store(s.root) if e["action"] == "orchestrator.file.write")[
        "payload"
    ]["effects"][0]
    artifact = s.root / effect["artifact_path"]
    artifact.write_text("{}")
    file.write_bytes(b"ok")
    assert inspect()["integrity"] == "artifact_invalid"
    artifact.unlink()
    assert inspect()["integrity"] == "checkout_match"
    file.write_bytes(b"diff")
    assert inspect()["status"] == "unavailable"


def test_legacy_binary(tmp_path):
    data = b"\xff\0"
    (tmp_path / "x").write_bytes(data)
    effect = dict(path="x", after_sha256=hashlib.sha256(data).hexdigest())
    r = delivery_integrity(tmp_path, {}, [effect], ["x"])
    assert r["git"]["status"] == "unknown"
    assert r["outputs"][0]["integrity"] == "checkout_match"
    bad = {"delivery": {"outputs": [dict(path="x", source="effect", sha256="a" * 64)]}}
    assert delivery_integrity(tmp_path, bad, [effect], ["x"])["outputs"][0]["integrity"] == "record_mismatch"
