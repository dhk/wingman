"""Opportunity summaries (#312): one row per assessed opportunity, best-effort extras."""

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from wingman.application.answers import save_answer
from wingman.application.opportunities import list_opportunity_summaries, render_opportunity_listing
from wingman.application.pack import _slug, build_application_pack
from wingman.application.people import add_person
from wingman.application.similarity import infer_company_from_title
from wingman.domain.opportunity import (
    FitVerdict,
    Opportunity,
    Requirement,
    RequirementAssessment,
    RequirementKind,
    count_verdicts,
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


def _requirement(name: str, quote: str) -> Requirement:
    return Requirement(
        name=name,
        kind=RequirementKind.REQUIRED,
        evidence=[EvidenceSpan(source_record_id="r", quote=quote)],
    )


def _seed(
    storage: Storage,
    title: str,
    source_record_id: str,
    created_at: datetime,
    verdicts: list[FitVerdict],
) -> Opportunity:
    """One opportunity with one requirement per verdict given, in order."""
    requirements = [_requirement(f"{title}-req-{i}", "asks for it") for i in range(len(verdicts))]
    assessments = [
        RequirementAssessment(
            requirement_id=requirement.requirement_id,
            verdict=verdict,
            rationale="because",
            confidence=0.5,
        )
        for requirement, verdict in zip(requirements, verdicts, strict=True)
    ]
    opportunity = Opportunity(
        title=title,
        source_record_id=source_record_id,
        next_action=f"Decide on {title}",
        requirements=requirements,
        assessments=assessments,
        created_at=created_at,
    )
    storage.save_opportunity(opportunity)
    return opportunity


def test_three_opportunities_return_three_named_entries(workspace: Config) -> None:
    base = datetime(2026, 1, 1, tzinfo=UTC)
    with Storage(workspace.db_path) as storage:
        first = _seed(storage, "Staff MLE at Acme", "r1", base, [FitVerdict.MET])
        second = _seed(
            storage, "Head of Data at Woven", "r2", base + timedelta(days=1), [FitVerdict.GAP]
        )
        third = _seed(
            storage,
            "Platform Lead at Globex",
            "r3",
            base + timedelta(days=2),
            [FitVerdict.UNKNOWN],
        )
        summaries = list_opportunity_summaries(storage, workspace)

    assert len(summaries) == 3
    # storage.list_opportunities' ORDER BY created_at is preserved, unreordered.
    assert [s.title for s in summaries] == [first.title, second.title, third.title]
    assert [s.opportunity_id for s in summaries] == [
        first.opportunity_id,
        second.opportunity_id,
        third.opportunity_id,
    ]
    for summary, opportunity in zip(summaries, (first, second, third), strict=True):
        assert summary.title == opportunity.title
        assert summary.next_action == opportunity.next_action
        assert summary.assessed_at == opportunity.created_at


def test_company_inference_matches_packs_existing_behavior(workspace: Config) -> None:
    with Storage(workspace.db_path) as storage:
        add_person("Jane Author", storage, company="Acme", position="Head of Data")
        opportunity = _seed(
            storage, "Staff MLE at Acme", "r1", datetime(2026, 1, 1, tzinfo=UTC), [FitVerdict.MET]
        )
        pack_report = build_application_pack("staff mle", workspace, storage)
        summaries = list_opportunity_summaries(storage, workspace)

    assert pack_report.company == "Acme"
    assert summaries[0].opportunity_id == opportunity.opportunity_id
    # Same underlying inference (application.similarity.infer_company_from_title)
    # backs both call sites, so they must agree.
    assert summaries[0].company == pack_report.company == "Acme"


def test_verdict_counts_match_fit_briefs_existing_behavior(workspace: Config) -> None:
    verdicts = [
        FitVerdict.MET,
        FitVerdict.MET,
        FitVerdict.PARTIAL,
        FitVerdict.GAP,
        FitVerdict.UNKNOWN,
    ]
    with Storage(workspace.db_path) as storage:
        opportunity = _seed(
            storage, "Staff MLE at Acme", "r1", datetime(2026, 1, 1, tzinfo=UTC), verdicts
        )
        summaries = list_opportunity_summaries(storage, workspace)

    expected = {
        verdict.value: count for verdict, count in count_verdicts(opportunity.assessments).items()
    }
    assert summaries[0].verdict_counts == expected
    assert summaries[0].verdict_counts == {"met": 2, "partial": 1, "gap": 1, "unknown": 1}


def test_pack_and_linked_answers_are_lookups_and_the_guess_is_labelled(
    workspace: Config,
) -> None:
    with Storage(workspace.db_path) as storage:
        add_person("Jane Author", storage, company="Acme", position="Head of Data")
        seeded = _seed(
            storage,
            "Staff MLE at Acme",
            "r1",
            datetime(2026, 1, 1, tzinfo=UTC),
            [FitVerdict.MET],
        )
        # No pack composed yet, no answers yet.
        [before] = list_opportunity_summaries(storage, workspace)
        assert before.pack_composed is False
        assert (before.answers_linked, before.answers_matched) == (0, 0)

        build_application_pack("staff mle", workspace, storage)
        save_answer("Why Acme?", "Because of the mission.", storage, company="Acme")
        save_answer(
            "Why this role?",
            "The streaming platform.",
            storage,
            company="Acme",
            opportunity_id=seeded.opportunity_id[:8],
        )
        [after] = list_opportunity_summaries(storage, workspace)

    assert after.pack_composed is True
    # The linked answer is counted exactly, and only there: the fuzzy guess
    # covers unlinked answers alone, so nothing is counted twice.
    assert (after.answers_linked, after.answers_matched) == (1, 1)

    # The approximation must be visible to callers, not silently presented
    # as fact (AGENTS.md #9, partial truth over polished fiction).
    module_doc = __import__(
        "wingman.application.opportunities", fromlist=["list_opportunity_summaries"]
    ).__doc__
    assert "best-effort" in module_doc.lower()
    assert "opportunity_id" in module_doc

    listing = render_opportunity_listing([after])
    assert "pack composed" in listing
    assert "answers: 1 linked, ~1 (approx)" in listing


def test_a_pack_survives_a_custom_out_dir_and_a_renamed_title(
    workspace: Config, tmp_path: Path
) -> None:
    """#498: the glob missed both of these; the recorded path does not."""
    elsewhere = tmp_path / "my-packs"
    with Storage(workspace.db_path) as storage:
        seeded = _seed(
            storage, "Staff MLE at Acme", "r1", datetime(2026, 1, 1, tzinfo=UTC), [FitVerdict.MET]
        )
        report = build_application_pack("staff mle", workspace, storage, out_dir=elsewhere)
        storage.save_opportunity(seeded.model_copy(update={"title": "Principal MLE at Acme"}))
        [renamed] = list_opportunity_summaries(storage, workspace)
        assert renamed.title == "Principal MLE at Acme"
        assert renamed.pack_composed is True

        Path(report.path).unlink()
        [gone] = list_opportunity_summaries(storage, workspace)
    assert gone.pack_composed is False
    # Nothing under the default packs dir matched either: the old glob
    # would have said "no pack" for the renamed title all along.
    assert not any((workspace.reports_dir / "packs").glob(f"pack-{_slug(renamed.title)}-*.md"))


def test_linking_an_answer_to_an_unknown_opportunity_saves_nothing(workspace: Config) -> None:
    from wingman.application.ingest import IngestError

    with Storage(workspace.db_path) as storage:
        _seed(
            storage, "Staff MLE at Acme", "r1", datetime(2026, 1, 1, tzinfo=UTC), [FitVerdict.MET]
        )
        with pytest.raises(IngestError, match="no assessed opportunity"):
            save_answer("Why Acme?", "Mission.", storage, opportunity_id="ffffffff")
        assert storage.list_answers() == []


def test_qa_capture_links_a_banked_answer_but_not_profile_evidence(workspace: Config) -> None:
    from wingman.application.ingest import IngestError
    from wingman.application.qa_capture import capture_qa

    with Storage(workspace.db_path) as storage:
        seeded = _seed(
            storage, "Staff MLE at Acme", "r1", datetime(2026, 1, 1, tzinfo=UTC), [FitVerdict.MET]
        )
        capture_qa(
            "Have you shipped an LLM product?",
            "Yes, two.",
            workspace,
            storage,
            destination="answers",
            opportunity_id=seeded.opportunity_id,
        )
        [banked] = storage.list_answers()
        assert banked.opportunity_id == seeded.opportunity_id
        with pytest.raises(IngestError, match="only an answer-bank entry"):
            capture_qa(
                "What did you ship?",
                "Two LLM products.",
                workspace,
                storage,
                opportunity_id=seeded.opportunity_id,
            )
        assert storage.list_profile_items() == []


def test_render_opportunity_listing_shape(workspace: Config) -> None:
    with Storage(workspace.db_path) as storage:
        _seed(
            storage, "Staff MLE at Acme", "r1", datetime(2026, 1, 1, tzinfo=UTC), [FitVerdict.MET]
        )
        _seed(
            storage,
            "Head of Data at Woven",
            "r2",
            datetime(2026, 1, 2, tzinfo=UTC),
            [FitVerdict.GAP],
        )
        summaries = list_opportunity_summaries(storage, workspace)

    listing = render_opportunity_listing(summaries)
    lines = listing.splitlines()
    assert len(lines) == 3  # one line per opportunity + a total count line
    assert lines[0].startswith("Staff MLE at Acme")
    assert lines[1].startswith("Head of Data at Woven")
    assert lines[-1] == "2 opportunities."


def test_render_opportunity_listing_empty(workspace: Config) -> None:
    with Storage(workspace.db_path) as storage:
        summaries = list_opportunity_summaries(storage, workspace)
    assert summaries == []
    assert "No assessed opportunities" in render_opportunity_listing(summaries)


def test_infer_company_from_title_used_directly_matches_pack(workspace: Config) -> None:
    """Sanity check that the promoted helper behaves exactly like the old
    private pack._infer_company did (#312)."""
    with Storage(workspace.db_path) as storage:
        add_person("Jane Author", storage, company="Acme", position="Head of Data")
        assert infer_company_from_title("Staff MLE at Acme", storage) == "Acme"
        assert infer_company_from_title("Staff MLE at Nowhere Co", storage) is None


def test_a_placeholder_company_no_longer_matches_inside_a_word(workspace: Config) -> None:
    """LinkedIn writes "NA" into the company column of a connection with no
    employer, so an imported person arrives carrying it as a real company.
    company_key("NA") is "na", which is a substring of "data-a[na]lyst" —
    the bare `in` test attributed the role to a company that does not exist
    and then listed everyone else carrying the placeholder as colleagues.
    """
    with Storage(workspace.db_path) as storage:
        add_person("Rob Placeholder", storage, company="NA", position="Retired")
        title = "Source: https://cursor.com/careers/data-analyst-user-operations"
        assert infer_company_from_title(title, storage) is None
        for word in ("Manager, Analytics", "International Sales", "National Accounts Lead"):
            assert infer_company_from_title(word, storage) is None


def test_short_company_names_still_match_as_whole_words(workspace: Config) -> None:
    """The fix is a boundary check, not a length floor: two-character
    company names are real and must keep working."""
    with Storage(workspace.db_path) as storage:
        add_person("Pat Printer", storage, company="HP", position="Engineer")
        assert infer_company_from_title("Data Analyst at HP", storage) == "HP"
        assert infer_company_from_title("HP, Staff Engineer", storage) == "HP"
        # ...but not buried inside another word.
        assert infer_company_from_title("Head of HPC Strategy", storage) is None


def test_the_longest_matching_company_still_wins(workspace: Config) -> None:
    """Boundary matching must not disturb the existing specific-beats-generic
    rule that makes Anthropic roles resolve correctly today."""
    with Storage(workspace.db_path) as storage:
        add_person("Ann Broad", storage, company="AI", position="Founder")
        add_person("Ann Narrow", storage, company="AI Deployment", position="Lead")
        assert infer_company_from_title("Manager at AI Deployment", storage) == "AI Deployment"


def test_a_company_name_with_punctuation_still_anchors(workspace: Config) -> None:
    """Lookarounds rather than \\b, so a key bordered by punctuation matches."""
    with Storage(workspace.db_path) as storage:
        add_person("Sam Assoc", storage, company="iO Associates - US", position="Recruiter")
        assert (
            infer_company_from_title("Analyst, iO Associates - US", storage) == "iO Associates - US"
        )


def test_a_punctuation_only_company_is_never_matched(workspace: Config) -> None:
    """The same import that yields "NA" also yields "-", "." and "..". A bare
    "-" passes a whole-word check inside "Regional Director - AI Deployment",
    so the boundary rule alone is not enough: a key with no alphanumeric
    character in it is a placeholder and never a name."""
    with Storage(workspace.db_path) as storage:
        add_person("Dash Person", storage, company="-", position="Unknown")
        add_person("Dot Person", storage, company="..", position="Unknown")
        assert infer_company_from_title("Regional Director - AI Deployment", storage) is None
        assert infer_company_from_title("Head of Data .. Strategy", storage) is None


def test_an_unreadable_pack_dir_is_reported_not_raised_or_called_absent(
    workspace: Config, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Codex on #736: Path.is_file() raises on EACCES, which took down the
    whole listing. The container runs as root, so the denial is simulated."""
    locked = tmp_path / "locked-packs"
    with Storage(workspace.db_path) as storage:
        _seed(
            storage, "Staff MLE at Acme", "r1", datetime(2026, 1, 1, tzinfo=UTC), [FitVerdict.MET]
        )
        _seed(storage, "Head of Data at Woven", "r2", datetime(2026, 1, 2, tzinfo=UTC), [])
        build_application_pack("staff mle", workspace, storage, out_dir=locked)

        real_stat = Path.stat

        def denied(self: Path, *args: object, **kwargs: object) -> object:
            if self.is_relative_to(locked):
                raise PermissionError(13, "Permission denied", str(self))
            return real_stat(self, *args, **kwargs)  # type: ignore[arg-type]

        monkeypatch.setattr(Path, "stat", denied)
        summaries = list_opportunity_summaries(storage, workspace)

    staff = next(summary for summary in summaries if summary.title.startswith("Staff"))
    assert len(summaries) == 2  # the other opportunity still lists
    assert (staff.pack_composed, staff.pack_unreadable) == (False, True)
    assert "cannot read where it was written" in render_opportunity_listing([staff])
