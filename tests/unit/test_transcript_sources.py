"""Transcript source configuration and its dry run (RFC-094, slice 1)."""

import os
import time
from collections.abc import Iterator
from pathlib import Path

import pytest
from typer.testing import CliRunner

from wingman import mcp_server
from wingman.application.ingest import IngestError
from wingman.application.transcript_sources import (
    add_source,
    check_source,
    drop_dir,
    list_sources,
    remove_source,
    update_source,
)
from wingman.cli.main import app
from wingman.infrastructure.config import ENV_DATA_DIR, Config, load_config
from wingman.infrastructure.storage import Storage


@pytest.fixture
def config(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Config:
    monkeypatch.setenv(ENV_DATA_DIR, str(tmp_path / "ws"))
    config = load_config()
    for directory in (config.data_dir, config.inbox_dir, config.reports_dir):
        directory.mkdir(parents=True)
    Storage(config.db_path).close()
    return config


@pytest.fixture
def storage(config: Config) -> Iterator[Storage]:
    with Storage(config.db_path) as storage:
        yield storage


def test_add_update_list_remove(config: Config, storage: Storage) -> None:
    add_source("wispr-main", "wispr_flow", storage, config, locator={"folder": "Calls"})
    update_source("wispr-main", storage, enabled=False)
    listed = list_sources(storage)
    assert "disabled" in listed and "folder='Calls'" in listed
    remove_source("wispr-main", storage)
    assert list_sources(storage) == "No transcript sources configured."


@pytest.mark.parametrize(
    ("source_id", "kind", "locator"),
    [
        ("../other", "file_drop", {}),
        ("drop", "file_drop", {"path": "/etc"}),
        ("wispr", "wispr_flow", {"api_token": "secret-value"}),
        ("zoom", "zoom", {}),
    ],
    ids=["path-as-id", "server-path", "credential", "unknown-kind"],
)
def test_unsafe_or_unknown_sources_are_refused(
    config: Config, storage: Storage, source_id: str, kind: str, locator: dict[str, str]
) -> None:
    with pytest.raises(IngestError, match="nothing was saved") as refused:
        add_source(source_id, kind, storage, config, locator=locator)
    assert "secret-value" not in str(refused.value)
    assert storage.list_transcript_sources() == []


def test_dry_run_reports_without_saving(config: Config, storage: Storage, tmp_path: Path) -> None:
    add_source("drop", "file_drop", storage, config)
    folder = drop_dir(config, "drop")
    (folder / "recent.md").write_text("a call")
    (folder / "old.txt").write_text("an older call")
    stale = time.time() - 40 * 86400
    os.utime(folder / "old.txt", (stale, stale))
    outside = tmp_path / "private.txt"
    outside.write_text("not yours")
    (folder / "link.txt").symlink_to(outside)

    report = check_source("drop", storage, config)
    assert "Would fetch 1;" in report and "recent.md [new]" in report
    assert "old.txt (older than the lookback)" in report
    assert "link.txt (not a regular" in report
    assert storage.transcript_ledger_hash("drop", "recent.md") is None


def test_dry_run_refuses_a_linked_drop_folder(
    config: Config, storage: Storage, tmp_path: Path
) -> None:
    add_source("drop", "file_drop", storage, config)
    folder = drop_dir(config, "drop")
    folder.rmdir()
    folder.symlink_to(tmp_path)
    with pytest.raises(IngestError, match="outside the workspace inbox"):
        check_source("drop", storage, config)


def test_connector_kinds_say_they_cannot_be_tested(config: Config, storage: Storage) -> None:
    add_source("gemini", "gemini_drive", storage, config)
    assert "Nothing was fetched" in check_source("gemini", storage, config)


def test_cli_and_mcp_share_the_configuration(config: Config) -> None:
    runner = CliRunner()
    added = runner.invoke(
        app, ["transcripts", "sources", "add", "wispr", "--kind", "wispr_flow", "--folder", "Calls"]
    )
    assert added.exit_code == 0, added.output
    assert "folder='Calls'" in mcp_server.transcript_sources("list")
    assert "Updated" in mcp_server.transcript_sources("update", "wispr", lookback_days=7)
    listed = runner.invoke(app, ["transcripts", "sources", "list"])
    assert "7-day lookback" in listed.output
    assert "failed" in mcp_server.transcript_sources("remove", "absent")


def test_a_drop_folder_that_cannot_be_made_saves_nothing(config: Config, storage: Storage) -> None:
    (config.inbox_dir / "transcript-drop").write_text("in the way")
    with pytest.raises(OSError):
        add_source("drop", "file_drop", storage, config)
    assert storage.list_transcript_sources() == []
