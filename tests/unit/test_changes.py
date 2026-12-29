"""changes_since (#504): ids only, for a cheap dashboard refresh."""

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from wingman.application.changes import changes_since, parse_since
from wingman.application.ingest import IngestError
from wingman.application.job_scoring import save_criteria
from wingman.application.people import add_person
from wingman.domain.corpus import CorpusDocument
from wingman.domain.opportunity import (
    FitVerdict,
    Opportunity,
    OpportunityEvent,
    OpportunityStatus,
    Requirement,
    RequirementAssessment,
    RequirementKind,
)
from wingman.domain.profile import EvidenceSpan
from wingman.infrastructure.config import Config, load_config
from wingman.infrastructure.storage import Storage


@pytest.fixture
def workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Config:
    monkeypatch.setenv("WINGMAN_DATA_DIR", str(tmp_path / "ws"))
    config = load_config()
    for directory in (config.data_dir, config.inbox_dir, config.reports_dir):
        directory.mkdir(parents=True)
    return config


@pytest.fixture(autouse=True)
def no_overlap(monkeypatch: pytest.MonkeyPatch) -> None:
    """Exact intervals for the tests about what is marked; the overlap's
    own tests below restore it."""
    monkeypatch.setattr("wingman.application.changes.CURSOR_OVERLAP", timedelta(0))


def _real_overlap(monkeypatch: pytest.MonkeyPatch) -> None:
    from wingman.application import changes

    monkeypatch.setattr(changes, "CURSOR_OVERLAP", timedelta(seconds=5))


def _opportunity(title: str, source_record_id: str) -> Opportunity:
    requirement = Requirement(
        name=f"{title} req",
        kind=RequirementKind.REQUIRED,
        evidence=[EvidenceSpan(source_record_id=source_record_id, quote="asks for it")],
    )
    return Opportunity(
        title=title,
        source_record_id=source_record_id,
        next_action="apply",
        requirements=[requirement],
        assessments=[
            RequirementAssessment(
                requirement_id=requirement.requirement_id,
                verdict=FitVerdict.MET,
                rationale="because",
                confidence=0.5,
            )
        ],
    )


def _mark(storage: Storage, config: Config) -> datetime:
    """A cursor taken now: what a dashboard holds after one refresh."""
    return changes_since(datetime.now(UTC) - timedelta(days=1), config, storage).as_of


def test_a_quiet_interval_returns_nothing(workspace: Config) -> None:
    with Storage(workspace.db_path) as storage:
        storage.save_opportunity(_opportunity("Staff MLE", "r1"))
        add_person("Jane Author", storage, company="Acme")
        cursor = _mark(storage, workspace)
        changes = changes_since(cursor, workspace, storage)
    assert (changes.opportunities, changes.people, changes.corpus) == ([], [], [])
    assert (changes.digest, changes.criteria) == (False, False)
    assert changes.as_of >= cursor


def test_reassessing_one_opportunity_reports_exactly_its_id(workspace: Config) -> None:
    with Storage(workspace.db_path) as storage:
        first = _opportunity("Staff MLE", "r1")
        storage.save_opportunity(first)
        storage.save_opportunity(_opportunity("Head of Data", "r2"))
        cursor = _mark(storage, workspace)
        # A re-assessment arrives as a fresh object for the same source; the
        # stored row keeps its first id, and that is the id reported.
        storage.save_opportunity(_opportunity("Staff MLE (re-assessed)", "r1"))
        changes = changes_since(cursor, workspace, storage)
    assert changes.opportunities == [first.opportunity_id]
    assert (changes.people, changes.corpus, changes.digest) == ([], [], False)


def test_a_stage_change_marks_its_opportunity(workspace: Config) -> None:
    with Storage(workspace.db_path) as storage:
        saved = _opportunity("Staff MLE", "r1")
        storage.save_opportunity(saved)
        cursor = _mark(storage, workspace)
        storage.add_opportunity_event(
            OpportunityEvent(opportunity_id=saved.opportunity_id, stage=OpportunityStatus.APPLIED)
        )
        changes = changes_since(cursor, workspace, storage)
    assert changes.opportunities == [saved.opportunity_id]


def test_people_and_corpus_writes_are_marked_including_a_deletion(workspace: Config) -> None:
    with Storage(workspace.db_path) as storage:
        kept, _ = add_person("Jane Author", storage, company="Acme")
        gone, _ = add_person("Old Contact", storage)
        cursor = _mark(storage, workspace)
        storage.update_person(kept.model_copy(update={"position": "Head of Data"}))
        storage.delete_person(gone.person_id)
        document = CorpusDocument(
            source_record_id="s1", source_type="essay", title="On data", word_count=3
        )
        storage.add_corpus_document(document, "On data, briefly.")
        changes = changes_since(cursor, workspace, storage)
    assert sorted(changes.people) == sorted([kept.person_id, gone.person_id])
    assert changes.corpus == [document.doc_id]
    assert changes.opportunities == []


def test_a_triage_verdict_or_a_new_digest_file_flags_the_digest(workspace: Config) -> None:
    with Storage(workspace.db_path) as storage:
        cursor = _mark(storage, workspace)
        storage.set_action_verdict("news:jane", "mute")
        assert changes_since(cursor, workspace, storage).digest is True

        cursor = _mark(storage, workspace)
        assert changes_since(cursor, workspace, storage).digest is False
        digests = workspace.reports_dir / "digests"
        digests.mkdir()
        (digests / "overnight-20261229T050000Z.md").write_text("# Digest\n", encoding="utf-8")
        assert changes_since(cursor, workspace, storage).digest is True


def test_saving_criteria_flags_criteria(workspace: Config) -> None:
    with Storage(workspace.db_path) as storage:
        cursor = _mark(storage, workspace)
        save_criteria(workspace, "Must be remote.")
        changes = changes_since(cursor, workspace, storage)
    assert changes.criteria is True
    assert changes.digest is False


@pytest.mark.parametrize("text", ["", "yesterday", "2026-12-29T05:00:00"])
def test_since_must_be_a_timestamp_with_a_timezone(text: str) -> None:
    with pytest.raises(IngestError):
        parse_since(text)


def test_since_accepts_z_and_offsets() -> None:
    assert parse_since("2026-12-29T05:00:00Z") == datetime(2026, 12, 29, 5, tzinfo=UTC)
    assert parse_since("2026-12-28T21:00:00-08:00") == datetime(2026, 12, 29, 5, tzinfo=UTC)


def test_a_write_committing_after_a_poll_is_not_skipped(
    workspace: Config, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Codex on #737: a mark stamped before its commit, polled in between,
    must still reach the next poll."""
    _real_overlap(monkeypatch)
    with Storage(workspace.db_path) as reader, Storage(workspace.db_path) as writer:
        saved = _opportunity("Staff MLE", "r1")
        writer.save_opportunity(saved)
        cursor = changes_since(datetime.now(UTC), workspace, reader).as_of
        # The writer stamps its mark, then a poll lands before the commit.
        writer._mark_changed("opportunity", saved.opportunity_id)
        between = changes_since(cursor, workspace, reader)
        writer._conn.commit()
        after = changes_since(between.as_of, workspace, reader)
    assert saved.opportunity_id in after.opportunities


def test_an_expired_snooze_flags_the_digest(workspace: Config) -> None:
    """Codex on #737: a snooze running out changes the digest with no write."""
    with Storage(workspace.db_path) as storage:
        storage.set_action_verdict("news:jane", "snooze", until="2026-01-01")
        storage._conn.execute(
            "UPDATE change_marks SET changed_at = ?",
            ((datetime.now(UTC) - timedelta(days=30)).isoformat(),),
        )
        storage._conn.commit()
        changes = changes_since(datetime.now(UTC) - timedelta(days=1), workspace, storage)
        assert storage.list_action_verdicts() == []
    assert changes.digest is True


def test_composing_a_pack_marks_its_opportunity(workspace: Config) -> None:
    """#738: a new pack changes what the opportunity's row shows."""
    from wingman.application.pack import build_application_pack

    with Storage(workspace.db_path) as storage:
        packed = _opportunity("Staff MLE", "r1")
        storage.save_opportunity(packed)
        storage.save_opportunity(_opportunity("Head of Data", "r2"))
        cursor = _mark(storage, workspace)
        build_application_pack("staff mle", workspace, storage)
        changes = changes_since(cursor, workspace, storage)
    assert changes.opportunities == [packed.opportunity_id]
