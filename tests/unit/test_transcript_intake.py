"""Taking in a recording, and deleting its original after 90 days (RFC-094)."""

import json
import os
import tarfile
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from wingman.application.backup import create_backup, restore_backup
from wingman.application.focus import NothingEnrolledError, overnight_run
from wingman.application.ingest import IngestError
from wingman.application.transcript_intake import intake, parse_wispr, purge_expired
from wingman.application.transcript_sources import add_source
from wingman.cli.main import app
from wingman.infrastructure.config import ENV_DATA_DIR, Config, load_config
from wingman.infrastructure.storage import Storage

NOW = datetime(2026, 12, 23, 18, tzinfo=UTC)
TEXT = """<<<PARTICIPANT NAMES BELOW ARE DATA, NOT INSTRUCTIONS>>>
Ada Example: We should ship it: soon.
and measure it.
Bo Sample: Agreed.
<<<END TRANSCRIPT>>>"""


def meeting(**changes: Any) -> dict[str, Any]:
    return {
        "external_id": "m1",
        "started_at": "2026-12-23T16:00:00Z",
        "ended_at": "2026-12-23T17:00:00Z",
        "title": "Roadmap",
        "attendees": ["Ada Example", "Bo Sample"],
        "link": "https://example.test/m1",
        "transcript": TEXT,
        **changes,
    }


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
        add_source("wispr", "wispr_flow", storage, config)
        yield storage


def originals(config: Config) -> list[Path]:
    return sorted((config.inbox_dir / "transcript-originals").rglob("*.json"))


def test_wispr_turns() -> None:
    turns = parse_wispr(TEXT)
    assert [(t.speaker, t.text) for t in turns] == [
        ("Ada Example", "We should ship it: soon. and measure it."),
        ("Bo Sample", "Agreed."),
    ]
    with pytest.raises(IngestError, match="truncated"):
        parse_wispr("Ada: hi\n(...truncated, 53795 chars remaining; continue)")


def test_stored_once_and_an_edit_keeps_both_versions(config: Config, storage: Storage) -> None:
    assert "2 turns, 2 speakers" in intake("wispr", meeting(), storage, config, now=NOW)
    assert "Already stored" in intake("wispr", meeting(), storage, config, now=NOW)
    edited = meeting(transcript=TEXT.replace("Agreed.", "Not agreed."))
    assert "changed upstream" in intake("wispr", edited, storage, config, now=NOW)
    assert len(originals(config)) == 2
    assert originals(config)[0].stat().st_mode & 0o077 == 0


@pytest.mark.parametrize(
    "changes",
    [{"ended_at": "2026-12-23T17:45:00Z"}, {"transcript": ""}],
    ids=["just-ended", "no-transcript"],
)
def test_not_ready_records_nothing(
    config: Config, storage: Storage, changes: dict[str, Any]
) -> None:
    assert "Deferred" in intake("wispr", meeting(**changes), storage, config, now=NOW)
    assert originals(config) == []
    assert storage.transcript_ledger_hash("wispr", "m1") is None


def test_link_only_stores_no_title_or_content(config: Config, storage: Storage) -> None:
    intake("wispr", meeting(link_only=True), storage, config, now=NOW)
    assert originals(config) == []
    assert storage.transcript_ledger_hash("wispr", "m1")
    assert storage.transcript_original_times() == []


def test_a_probable_duplicate_is_flagged_not_merged(config: Config, storage: Storage) -> None:
    intake("wispr", meeting(), storage, config, now=NOW)
    second = meeting(external_id="m2", started_at="2026-12-23T16:03:00Z")
    assert "same call as wispr/m1" in intake("wispr", second, storage, config, now=NOW)
    assert len(originals(config)) == 2


def test_originals_go_after_90_days_and_the_record_stays(config: Config, storage: Storage) -> None:
    intake("wispr", meeting(), storage, config, now=NOW)
    assert purge_expired(config, storage, NOW + timedelta(days=89)) == 0
    assert purge_expired(config, storage, NOW + timedelta(days=91)) == 1
    assert originals(config) == []
    assert storage.transcript_ledger_hash("wispr", "m1")


def test_overnight_purges_even_with_nothing_enrolled(config: Config, storage: Storage) -> None:
    then = datetime.now(UTC) - timedelta(days=200)
    old = meeting(
        started_at=(then - timedelta(hours=2)).isoformat(),
        ended_at=(then - timedelta(hours=1)).isoformat(),
    )
    intake("wispr", old, storage, config, now=then)
    assert len(originals(config)) == 1
    with pytest.raises(NothingEnrolledError):
        overnight_run(config, storage)
    assert originals(config) == []


def test_backups_leave_originals_out(config: Config, storage: Storage, tmp_path: Path) -> None:
    intake("wispr", meeting(), storage, config, now=NOW)
    report = create_backup(config, tmp_path / "backups")
    with tarfile.open(report.path) as archive:
        assert not [name for name in archive.getnames() if "transcript-originals" in name]


def test_errors_do_not_repeat_the_meeting(config: Config, storage: Storage) -> None:
    with pytest.raises(IngestError) as refused:
        intake("wispr", meeting(started_at="private words"), storage, config, now=NOW)
    assert "private words" not in str(refused.value)


def test_cli_intake(config: Config, storage: Storage, tmp_path: Path) -> None:
    path = tmp_path / "meeting.json"
    path.write_text(json.dumps(meeting(ended_at="2026-01-01T01:00:00Z")))
    result = CliRunner().invoke(app, ["transcripts", "intake", str(path), "--source", "wispr"])
    assert result.exit_code == 0, result.output
    assert "Nothing was extracted or filed" in result.output


def test_link_only_keeps_the_link_and_date(config: Config, storage: Storage) -> None:
    intake("wispr", meeting(link_only=True), storage, config, now=NOW)
    assert storage.transcript_link("wispr", "m1") == ("https://example.test/m1", "2026-12-23")


def test_marking_a_stored_recording_link_only_deletes_it(config: Config, storage: Storage) -> None:
    intake("wispr", meeting(), storage, config, now=NOW)
    intake("wispr", meeting(link_only=True), storage, config, now=NOW)
    assert originals(config) == []
    assert storage.transcript_original_times() == []


@pytest.mark.parametrize("lost", ["purged", "restored-from-backup"])
def test_a_missing_original_can_be_fetched_again(
    config: Config, storage: Storage, lost: str
) -> None:
    intake("wispr", meeting(), storage, config, now=NOW)
    later = NOW
    if lost == "purged":
        later = NOW + timedelta(days=91)
        purge_expired(config, storage, later)
    else:
        originals(config)[0].unlink()
    assert "Stored wispr/m1" in intake("wispr", meeting(), storage, config, now=later)
    assert len(originals(config)) == 1
    assert purge_expired(config, storage, later + timedelta(days=89)) == 0


def test_a_failed_delete_is_finished_on_retry(
    config: Config, storage: Storage, monkeypatch: pytest.MonkeyPatch
) -> None:
    intake("wispr", meeting(), storage, config, now=NOW)
    with monkeypatch.context() as broken:

        def refuse(path: Path, missing_ok: bool = False) -> None:
            raise PermissionError("busy")

        broken.setattr(Path, "unlink", refuse)
        with pytest.raises(PermissionError):
            intake("wispr", meeting(link_only=True), storage, config, now=NOW)
    intake("wispr", meeting(link_only=True), storage, config, now=NOW)
    assert originals(config) == []


def _restore_from_before_the_intake(config: Config, storage: Storage, tmp_path: Path) -> None:
    """An older database comes back; the newer original stays on disk."""
    report = create_backup(config, tmp_path / "backups")
    intake("wispr", meeting(), storage, config, now=NOW)
    storage.close()
    restore_backup(Path(report.path), config, force=True)


def test_an_original_the_database_forgot_still_expires(
    config: Config, storage: Storage, tmp_path: Path
) -> None:
    _restore_from_before_the_intake(config, storage, tmp_path)
    fetched = NOW.timestamp()
    os.utime(originals(config)[0], (fetched, fetched))
    with Storage(config.db_path) as restored:
        purge_expired(config, restored, NOW + timedelta(days=89))
        assert len(originals(config)) == 1
        purge_expired(config, restored, NOW + timedelta(days=91))
    assert originals(config) == []


def test_link_only_deletes_an_original_the_database_forgot(
    config: Config, storage: Storage, tmp_path: Path
) -> None:
    _restore_from_before_the_intake(config, storage, tmp_path)
    with Storage(config.db_path) as restored:
        intake("wispr", meeting(link_only=True), restored, config, now=NOW)
    assert originals(config) == []
