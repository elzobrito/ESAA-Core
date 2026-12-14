import pytest
from test_contract_migrate import _install_legacy, _workspace

from esaa import contract_migrate as m
from esaa.errors import ESAAError


def setup(root):
    _workspace(root)
    _install_legacy(root)
    paths = [root / ".roadmap" / name for name in m.MIGRATABLE_SCHEMAS]
    paths[0].write_bytes(paths[0].read_bytes().strip().replace(b"\n", b"\r\n"))
    return paths


def test_compensate(tmp_path, monkeypatch):
    paths = setup(tmp_path) + [tmp_path / ".roadmap/activity.jsonl"]
    before = [p.read_bytes() for p in paths]
    write = m._write_atomic

    def fail(path, text):
        if path == paths[1]:
            raise OSError("fault")
        write(path, text)

    monkeypatch.setattr(m, "_write_atomic", fail)
    with pytest.raises(ESAAError):
        m.migrate_active_contracts(tmp_path, emit_events=True)
    assert before == [p.read_bytes() for p in paths]


def test_exact_roundtrip(tmp_path):
    paths = setup(tmp_path)
    before = [p.read_bytes() for p in paths]
    backup = m.migrate_active_contracts(tmp_path, emit_events=True)["backup_dir"]
    assert m.revert_active_contracts(tmp_path, backup, emit_events=True)["applied"]
    assert before == [p.read_bytes() for p in paths]
    log = tmp_path / ".roadmap/activity.jsonl"
    events = log.read_bytes()
    assert m.revert_active_contracts(tmp_path, backup, emit_events=True)["status"] == "unchanged"
    assert log.read_bytes() == events
    assert m.check_contract_drift(tmp_path)["contract_status"] == "ok"


@pytest.mark.parametrize("target", ["backup", "live", "manifest"])
def test_tampering(tmp_path, target):
    paths = setup(tmp_path)
    backup = tmp_path / m.migrate_active_contracts(tmp_path)["backup_dir"]
    path = {"live": paths[1], "backup": backup / paths[1].name, "manifest": backup / "manifest.json"}[target]
    path.write_bytes(path.read_bytes() + b" ")
    before = [p.read_bytes() for p in paths]
    with pytest.raises(ESAAError):
        m.revert_active_contracts(tmp_path, str(backup))
    assert before == [p.read_bytes() for p in paths]
