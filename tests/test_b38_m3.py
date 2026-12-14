import json

from test_agent_05 import query
from test_contract_migrate import _install_legacy, _workspace

from esaa.cli import main


def test_preview_and_help(tmp_path, capsys):
    _workspace(tmp_path)
    _install_legacy(tmp_path)

    def preview():
        return query(tmp_path, capsys, "contract", "migrate", "--dry-run")

    dry = preview()
    assert (
        dry["migration_required"]
        and dry["status"] == "dry_run"
        and not dry["files_changed"]
        and not dry["applied"]
    )
    assert len(dry["files_planned"]) == 2
    args = [
        "--root",
        str(tmp_path),
        "--recovery",
        "task",
        "create",
        "A",
        "--kind",
        "impl",
        "--title",
        "Title",
        "--acceptance-criterion",
        "one",
        "--request-id",
        "create",
    ]
    assert main(args) == 1
    err = json.loads(capsys.readouterr().err)
    assert err["error_code"] == "CONTRACT_MIGRATION_REQUIRED"
    assert err["contract_diff"]["fields"] == dry["fields"]
    assert err["next_step"] == "contract migrate --dry-run"
    applied = query(tmp_path, capsys, "contract", "migrate", "--request-id", "apply")
    assert applied["applied"] and applied["files_changed"] == dry["files_planned"]
    assert not preview()["migration_required"]
    rev = query(tmp_path, capsys, "contract", "revert", "--from", applied["backup_dir"], "--dry-run")
    assert rev["status"] == "dry_run" and not rev["applied"] and not rev["files_changed"]


def test_review_legacy_and_unrelated_error(tmp_path, capsys):
    s = _workspace(tmp_path)
    _install_legacy(tmp_path)
    s.create_task("A", "impl", "Title", request_id="create")
    s.claim_task("A", "agent-impl", request_id="claim")
    s.complete_task("A", "agent-impl", ["unit"], request_id="complete")
    args = [
        "--root",
        str(tmp_path),
        "review",
        "A",
        "--actor",
        "agent-qa",
        "--decision",
        "approve",
        "--review-mode",
        "functional",
        "--request-id",
        "review",
    ]
    assert main(args) == 1
    assert json.loads(capsys.readouterr().err)["error_code"] == "CONTRACT_MIGRATION_REQUIRED"
    assert (
        main(
            [
                "--root",
                str(tmp_path),
                "task",
                "create",
                "B",
                "--kind",
                "impl",
                "--title",
                " ",
                "--request-id",
                "blank",
            ]
        )
        == 1
    )
    assert json.loads(capsys.readouterr().err)["error_code"] == "SCHEMA_INVALID"
