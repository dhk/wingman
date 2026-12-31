"""Introducer briefing doc: propose, review-gate, render only approved."""

from pathlib import Path

import pytest

from wingman.application.answers import save_answer
from wingman.application.ingest import IngestError
from wingman.application.introducer_brief import (
    apply_decisions,
    propose_candidates,
    render_brief,
    render_review_packet,
)
from wingman.domain.profile import EvidenceSpan, ProfileItem, ProfileItemKind
from wingman.domain.provenance import ClaimClassification
from wingman.infrastructure.config import ENV_DATA_DIR, Config, load_config
from wingman.infrastructure.storage import Storage


@pytest.fixture
def workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Config:
    monkeypatch.setenv(ENV_DATA_DIR, str(tmp_path / "ws"))
    config = load_config()
    for directory in (config.data_dir, config.inbox_dir, config.reports_dir):
        directory.mkdir(parents=True)
    return config


def _item(kind: ProfileItemKind, name: str, **kwargs: object) -> ProfileItem:
    return ProfileItem(
        kind=kind,
        name=name,
        classification=ClaimClassification.FACT,
        confidence=0.9,
        evidence=[EvidenceSpan(source_record_id="src-1", quote=name)],
        prompt_version="test",
        extracted_by="test",
        **kwargs,  # type: ignore[arg-type]
    )


def _seed(storage: Storage) -> None:
    storage.add_profile_item(
        _item(
            ProfileItemKind.ROLE,
            "Head of Data at Example Health",
            title="Head of Data",
            company="Example Health",
        )
    )
    storage.add_profile_item(_item(ProfileItemKind.SKILL, "analytics engineering"))
    storage.add_profile_item(
        _item(
            ProfileItemKind.ACHIEVEMENT,
            "Invoice inputs",
            detail="Cut invoice-input turnaround from 14 days to 15 minutes.",
        )
    )
    storage.add_profile_item(
        _item(
            ProfileItemKind.INTERVIEW,
            "Fair play",
            subtype="values_pro",
            value_statement="I value fair play and people having the information to choose.",
        )
    )
    save_answer(
        "What are you looking for?",
        "A senior analytics role where measurement decides.",
        storage,
    )


def test_propose_draws_on_profile_interview_and_answer_bank(workspace: Config) -> None:
    with Storage(workspace.db_path) as storage:
        _seed(storage)
        candidates = propose_candidates(storage, name="Dave")
        packet = render_review_packet(candidates, introducer="Trent")
        assert "Dave is Head of Data at Example Health." in packet
        assert "One-liner to lift verbatim" in packet
        assert "fair play" in packet
        assert "measurement decides" in packet
        assert "AskUserQuestion" in packet
        assert {c.section for c in candidates} == {"bluf", "background"}


def test_unapproved_material_never_renders(workspace: Config) -> None:
    with Storage(workspace.db_path) as storage:
        _seed(storage)
        candidates = propose_candidates(storage, name="Dave")
        state = storage.get_introducer_brief_state()
        assert "Nothing approved yet" in render_brief(candidates, state, name="Dave")

        first = candidates[0]
        state = apply_decisions(storage, f"{first.candidate_id}=include", candidates)
        rendered = render_brief(candidates, state, name="Dave")
        assert first.text in rendered
        for other in candidates[1:]:
            assert other.text not in rendered


def test_exclusion_is_a_standing_rule_and_edit_renders(workspace: Config) -> None:
    with Storage(workspace.db_path) as storage:
        _seed(storage)
        candidates = propose_candidates(storage, name="Dave")
        refused, edited = candidates[0], candidates[1]
        apply_decisions(
            storage,
            f"{refused.candidate_id}=exclude\n{edited.candidate_id}=edit:Edited by Dave himself.",
            candidates,
        )
        regenerated = propose_candidates(storage, name="Dave")
        assert refused.candidate_id not in {c.candidate_id for c in regenerated}
        rendered = render_brief(regenerated, storage.get_introducer_brief_state(), name="Dave")
        assert "Edited by Dave himself." in rendered
        assert refused.text not in rendered


def test_unknown_candidate_verdict_is_refused(workspace: Config) -> None:
    with Storage(workspace.db_path) as storage:
        _seed(storage)
        candidates = propose_candidates(storage, name="Dave")
        with pytest.raises(IngestError):
            apply_decisions(storage, "deadbeef0000=include", candidates)
