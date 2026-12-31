"""Profile claims from a filed call transcript, confirmed one quote at a time (#394)."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from wingman.application.ingest import IngestError
from wingman.application.people import add_person
from wingman.application.transcript_claims import (
    confirm_claim,
    damage_flags,
    pending_claims,
    propose_claims,
    reject_claim,
    render_claims,
)
from wingman.application.transcript_import import file_transcript, preview_transcript
from wingman.cli.main import app
from wingman.infrastructure.config import ENV_DATA_DIR, load_config
from wingman.infrastructure.storage import Storage
from wingman.providers.base import ModelRequest, ModelResponse

CALL = b"""# Transcript

 Aug 5, 2026

## Coffee - Transcript

### 00:00:00

**Dave Holmes-Kinsella:** I built the data platform at Infinitus from scratch.

**Chuck Norris:** We work with a lot of nuclear power companies.

### 00:01:32

**Dave Holmes-Kinsella:** sorry so sorry so sorry, we cut claim costs by 30 percent.
"""


class Scripted:
    def __init__(self, items: list[dict]) -> None:
        self.items = items
        self.prompts: list[str] = []

    def complete(self, request: ModelRequest) -> ModelResponse:
        self.prompts.append(request.prompt)
        return ModelResponse(
            text=json.dumps({"items": self.items}),
            provider="scripted",
            model="scripted-1",
            latency_ms=0,
        )


def _item(name: str, quote: str, kind: str = "achievement") -> dict:
    return {
        "kind": kind,
        "name": name,
        "detail": "",
        "classification": "fact",
        "confidence": 0.9,
        "quotes": [quote],
    }


@pytest.fixture
def filed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv(ENV_DATA_DIR, str(tmp_path / "ws"))
    config = load_config()
    for path in (config.data_dir, config.inbox_dir, config.reports_dir):
        path.mkdir(parents=True, exist_ok=True)
    transcript, _preview, digest = preview_transcript(CALL, "call.md")
    with Storage(config.db_path) as storage:
        add_person("Chuck Patel", storage)
        file_transcript(CALL, "call.md", transcript, "Chuck Patel", digest, config, storage)
    return config, digest


def test_proposals_store_nothing_in_the_profile(filed) -> None:
    config, digest = filed
    provider = Scripted([_item("Built the data platform", "built the data platform")])
    with Storage(config.db_path) as storage:
        held, rejected = propose_claims(digest, "Dave Holmes-Kinsella", config, storage, provider)
        assert [c.item.name for c in held] == ["Built the data platform"]
        assert rejected == []
        assert storage.list_profile_items() == []
        assert len(pending_claims(storage)) == 1


def test_only_the_named_speakers_own_turns_are_read(filed) -> None:
    config, digest = filed
    provider = Scripted(
        [
            _item("Nuclear clients", "nuclear power companies"),
            _item("Built the data platform", "built the data platform"),
        ]
    )
    with Storage(config.db_path) as storage:
        held, rejected = propose_claims(digest, "Dave Holmes-Kinsella", config, storage, provider)
    assert "nuclear" not in provider.prompts[0]
    assert [c.item.name for c in held] == ["Built the data platform"]
    assert [r.name for r in rejected] == ["Nuclear clients"]


def test_a_quote_stitched_across_two_turns_is_rejected(filed) -> None:
    config, digest = filed
    provider = Scripted([_item("Stitched", "from scratch. sorry so")])
    with Storage(config.db_path) as storage:
        held, rejected = propose_claims(digest, "Dave Holmes-Kinsella", config, storage, provider)
    assert held == []
    assert "two turns" in rejected[0].reason


def test_damaged_quotes_are_flagged() -> None:
    assert damage_flags("sorry so sorry so sorry, we cut claim costs")
    assert damage_flags("the the the platform")
    assert damage_flags("um we shipped it")
    assert damage_flags("we cut claim costs by 30 percent") == []


def test_each_claim_is_confirmed_or_rejected_on_its_own(filed) -> None:
    config, digest = filed
    provider = Scripted(
        [
            _item("Built the data platform", "built the data platform"),
            _item("Cut costs", "sorry so sorry so sorry, we cut claim costs"),
        ]
    )
    with Storage(config.db_path) as storage:
        held, _ = propose_claims(digest, "Dave Holmes-Kinsella", config, storage, provider)
        shown = render_claims(held)
        assert "looks like transcription damage" in shown
        assert held[1].flags and not held[0].flags

        said = confirm_claim(
            held[0].short_id, config, storage, name="Built Infinitus's data platform"
        )
        assert said.startswith("Added to your profile")
        reject_claim(held[1].short_id, storage)

        items = storage.list_profile_items()
        assert [item.name for item in items] == ["Built Infinitus's data platform"]
        assert items[0].evidence[0].quote == "built the data platform"
        assert pending_claims(storage) == []
        with pytest.raises(IngestError):
            confirm_claim(held[1].short_id, config, storage)
    # The career artifacts follow the profile, as every other profile write does.
    assert "Built Infinitus's data platform" in (config.reports_dir / "career.md").read_text(
        encoding="utf-8"
    )


def test_a_clashing_claim_is_reported_as_a_conflict(filed) -> None:
    """Codex on PR 753: a claim that clashes with one from another source is
    stored as a conflict, and confirming must say so, not "Added"."""
    from uuid import uuid4

    from wingman.domain.profile import EvidenceSpan

    config, digest = filed
    provider = Scripted(
        [{**_item("Data platform", "built the data platform"), "detail": "From the call."}]
    )
    with Storage(config.db_path) as storage:
        held, _ = propose_claims(digest, "Dave Holmes-Kinsella", config, storage, provider)
        resume_claim = held[0].item.model_copy(
            update={
                "item_id": str(uuid4()),
                "detail": "From the resume.",
                "evidence": [EvidenceSpan(source_record_id="resume-record", quote="data platform")],
            }
        )
        storage.add_profile_item(resume_claim)
        said = confirm_claim(held[0].short_id, config, storage)
    assert said.startswith("Stored as a conflict")
    assert "resolve" in said


def test_an_unfiled_transcript_or_unknown_speaker_proposes_nothing(filed) -> None:
    config, digest = filed
    with Storage(config.db_path) as storage:
        with pytest.raises(IngestError, match="file it first"):
            propose_claims(
                hashlib.sha256(b"other").hexdigest(), "Dave", config, storage, Scripted([])
            )
        with pytest.raises(IngestError, match="speaker labels are"):
            propose_claims(digest, "Chuck Patel", config, storage, Scripted([]))


def test_cli_list_matches_mcp(filed, monkeypatch: pytest.MonkeyPatch) -> None:
    from wingman import mcp_server as mcp

    config, digest = filed
    with Storage(config.db_path) as storage:
        propose_claims(
            digest,
            "Dave Holmes-Kinsella",
            config,
            storage,
            Scripted([_item("Built the data platform", "built the data platform")]),
        )
    result = CliRunner().invoke(app, ["transcripts", "claims", "list"])
    assert result.exit_code == 0
    assert result.stdout.strip() == mcp.transcript_claims("list").strip()


def test_a_doubled_word_alone_is_not_flagged() -> None:
    assert damage_flags("we had had enough of the old warehouse") == []
