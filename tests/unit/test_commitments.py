"""Who owes whom (#435): built only from what the user tagged, never inferred."""

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from wingman.application.commitments import (
    STALE_AFTER_DAYS,
    mark_done,
    open_commitments,
    render_commitments,
)
from wingman.application.focus import _stale_commitment_actions
from wingman.application.ingest import IngestError
from wingman.application.people import add_person
from wingman.application.relationship import log_interaction, render_log_entry, save_objective
from wingman.application.subjects import log_for_subject
from wingman.domain.relationship import Owes
from wingman.domain.subject import SubjectKind
from wingman.infrastructure.config import ENV_DATA_DIR, Config, load_config
from wingman.infrastructure.storage import Storage


@pytest.fixture
def workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Config:
    monkeypatch.setenv(ENV_DATA_DIR, str(tmp_path / "ws"))
    config = load_config()
    config.data_dir.mkdir(parents=True)
    config.inbox_dir.mkdir(parents=True)
    return config


def test_tagged_entries_and_next_moves_are_listed_by_owner(workspace: Config) -> None:
    with Storage(workspace.db_path) as storage:
        add_person("Priya Rao", storage)
        add_person("Dev Shah", storage)
        log_interaction("Priya Rao", "Send her the eval deck", workspace, storage, owes=Owes.ME)
        log_interaction("Dev Shah", "He sends the demo times", workspace, storage, owes=Owes.THEM)
        log_interaction("Dev Shah", "Coffee, talked shop", workspace, storage)  # untagged
        save_objective("Dev Shah", "Peer", "Direct talk", "Ask about the infra role", storage)
        items = open_commitments(storage)
        text = render_commitments(items)

    assert {(i.person, i.owes, i.text) for i in items} == {
        ("Priya Rao", Owes.ME, "Send her the eval deck"),
        ("Dev Shah", Owes.THEM, "He sends the demo times"),
        ("Dev Shah", Owes.ME, "Ask about the infra role"),
    }
    me, them = text.split("Waiting on them")
    assert "Waiting on me (2):" in me and "eval deck" in me and "(next move)" in me
    assert "demo times" in them
    assert "Coffee" not in text


def test_done_drops_an_item_and_a_new_next_move_comes_back(workspace: Config) -> None:
    with Storage(workspace.db_path) as storage:
        add_person("Dev Shah", storage)
        save_objective("Dev Shah", "Peer", "Direct talk", "Ask about the role", storage)
        (item,) = open_commitments(storage)
        done = mark_done(item.short_id, storage)
        assert done.text == "Ask about the role"
        assert open_commitments(storage) == []
        save_objective("Dev Shah", "Peer", "Direct talk", "Send the writeup", storage)
        assert [i.text for i in open_commitments(storage)] == ["Send the writeup"]
        with pytest.raises(IngestError, match="no open commitment"):
            mark_done(item.short_id, storage)


def test_a_tagged_entry_shows_its_tag_in_the_log(workspace: Config) -> None:
    with Storage(workspace.db_path) as storage:
        add_person("Priya Rao", storage)
        report = log_interaction("Priya Rao", "Send the deck", workspace, storage, owes=Owes.ME)
    assert "[waiting on me]" in render_log_entry(report.entry)


def test_only_a_person_entry_can_be_owed(workspace: Config) -> None:
    with Storage(workspace.db_path) as storage:
        from wingman.application.subjects import add_subject

        add_subject(SubjectKind.INITIATIVE, "AI practice", storage)
        with pytest.raises(IngestError, match="only an entry about a person"):
            log_for_subject(
                SubjectKind.INITIATIVE, "AI practice", "x", workspace, storage, owes=Owes.ME
            )


def test_a_waiting_on_me_item_two_weeks_old_reaches_the_digest(workspace: Config) -> None:
    with Storage(workspace.db_path) as storage:
        add_person("Priya Rao", storage)
        add_person("Dev Shah", storage)
        old = log_interaction("Priya Rao", "Send the deck", workspace, storage, owes=Owes.ME)
        theirs = log_interaction("Dev Shah", "Demo times", workspace, storage, owes=Owes.THEM)
        fresh = log_interaction("Dev Shah", "Reply re: role", workspace, storage, owes=Owes.ME)
        stale = datetime.now(UTC) - timedelta(days=STALE_AFTER_DAYS + 1)
        for entry in (old.entry, theirs.entry):
            storage._conn.execute(
                "UPDATE relationship_log SET payload = ?, happened_at = ? WHERE entry_id = ?",
                (
                    entry.model_copy(update={"happened_at": stale}).model_dump_json(),
                    stale.isoformat(),
                    entry.entry_id,
                ),
            )
        storage._conn.commit()
        actions = _stale_commitment_actions(storage)
    assert len(actions) == 1
    assert actions[0].who == "Priya Rao"
    assert "Send the deck" in actions[0].why
    assert actions[0].key.startswith("commitment:")
    assert fresh.entry.owes is Owes.ME
