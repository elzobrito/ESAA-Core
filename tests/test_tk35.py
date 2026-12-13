import json
from copy import deepcopy

import pytest
from test_dispatch_next_command import workspace as workspace

from esaa.cli import main
from esaa.context_cache import ContextSession, reference_contexts


def read(s, capsys, *args):
    assert main(["--root", str(s.root), "--runner", "codex", *args]) == 0
    return capsys.readouterr().out


def test_default_compact_and_lossless(workspace, capsys):
    s = workspace
    s.create_task("A", "impl", "Revisão de conteúdo")
    s.claim_task("A", "agent-impl")
    before = {p: p.read_bytes() for p in s.root.rglob("*") if p.is_file()}
    args = ["dispatch-context", "A", "--actor", "agent-impl"]
    wire = read(s, capsys, *args)
    expected = json.loads(wire)
    assert expected == s.dispatch_context("A", actor="agent-impl")
    assert len(wire.splitlines()) == 1
    session = ContextSession()

    def fetch(flags):
        return json.loads(read(s, capsys, *args, *flags))

    cold = session.exchange(fetch)
    warm = session.exchange(fetch)
    assert warm["context_ref"] == cold["context_sha256"]
    assert "schema_slice" not in warm and "boundaries" not in warm
    assert warm["admission"] == expected["admission"] and warm["task"] == expected["task"]
    cold["lessons"].clear()
    assert session.accept(warm) == expected
    assert session.exchange(fetch, expand=True) == expected
    for level in ("full", "diagnostic"):
        full = json.loads(read(s, capsys, *args, "--detail", level, *session.options()))
        assert full["schema_slice"] == expected["schema_slice"] and "context_ref" not in full
    assert before == {p: p.read_bytes() for p in s.root.rglob("*") if p.is_file()}


def test_cache_scope_and_validation(workspace):
    workspace.create_task("A", "impl", "A")
    ctx = workspace.dispatch_context("A")
    session = ContextSession(1)
    first = deepcopy(ctx)
    reference_contexts(first, ["new"])
    digest = first["context_sha256"]
    assert session.accept(first) == ctx
    for key in ("actor", "runner", "root", "runtime", "action", "contract_sha256"):
        altered = deepcopy(ctx)
        altered["admission"][key] = "changed"
        reference_contexts(altered, [digest])
        assert "schema_slice" in altered and altered["context_sha256"] != digest
    first["lessons"] = []
    with pytest.raises(ValueError):
        session.accept(first)
    hit = deepcopy(ctx)
    reference_contexts(hit, [digest])
    with pytest.raises(ValueError):
        ContextSession().accept(hit)
    altered = deepcopy(ctx)
    altered["lessons"] = []
    reference_contexts(altered, [digest])
    session.accept(altered)
    with pytest.raises(ValueError):
        session.accept(hit)


def test_resume_and_live_revision(workspace, capsys):
    s = workspace
    s.create_task("A", "impl", "A")
    session = ContextSession()

    def invoke(*args):
        return session.exchange(lambda flags: json.loads(read(s, capsys, *args, *flags)))

    result = invoke("claim", "A", "--actor", "agent-impl", "--include-context")
    first = result["next_context"]
    s.create_task("B", "impl", "B")
    row = invoke("resume", "--actor", "agent-impl")["tasks"][0]
    assert row["context_ref"] == first["context_sha256"]
    assert row["admission"]["last_event_seq"] > first["last_event_seq"]
    path = s.root / ".roadmap/AGENT_CONTRACT.yaml"
    path.write_text(path.read_text() + "\n# new contract\n")
    fresh = invoke("dispatch-context", "A", "--actor", "agent-impl")
    assert "schema_slice" in fresh and fresh["context_sha256"] != first["context_sha256"]
