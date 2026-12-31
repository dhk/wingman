"""Initiatives: per-initiative completion over the three dimensions.

Pure derivation from CompletenessReport — fixtures construct the report
directly, no storage. Design: docs/COMPLETION-DESIGN.md.
"""

from datetime import UTC, datetime

from wingman.application.completeness import (
    CareerProfileCompleteness,
    CompanyCompleteness,
    CompletenessReport,
    InterviewCompleteness,
    JobCriteriaCompleteness,
    OpportunityCompleteness,
    PersonCompleteness,
    ValuesCompleteness,
)
from wingman.application.initiatives import initiative_readout
from wingman.reporting.completeness import render_completeness_markdown
from wingman.reporting.completeness_html import render_completeness_html


def _report(**overrides: object) -> CompletenessReport:
    base: dict[str, object] = {
        "generated_at": datetime(2026, 12, 31, tzinfo=UTC),
        "career": CareerProfileCompleteness(
            roles=0, achievements=0, skills=0, testimonials=0
        ),
        "job_criteria": JobCriteriaCompleteness(exists=False),
        "people": [],
        "companies": [],
        "values": ValuesCompleteness(
            captures=0, subtypes=0, min_items=6, min_subtypes=3, profile_built=False
        ),
        "interview": [],
        "opportunities": OpportunityCompleteness(assessed=0),
    }
    base.update(overrides)
    return CompletenessReport(**base)  # type: ignore[arg-type]


def _initiative(report: CompletenessReport, slug: str):  # type: ignore[no-untyped-def]
    for dimension in initiative_readout(report).dimensions:
        for initiative in dimension.initiatives:
            if initiative.slug == slug:
                return initiative
    raise AssertionError(f"no initiative {slug}")


def test_three_dimensions_in_order() -> None:
    readout = initiative_readout(_report())
    assert [d.title for d in readout.dimensions] == [
        "Who you are",
        "How you present",
        "Progress and activities",
    ]


def test_empty_workspace_every_initiative_has_named_gaps() -> None:
    readout = initiative_readout(_report())
    for dimension in readout.dimensions:
        assert dimension.initiatives
        for initiative in dimension.initiatives:
            assert not initiative.complete
            assert initiative.gaps


def test_counts_only_where_denominator_exists() -> None:
    values = _initiative(_report(), "values")
    assert any(gap.label == "value captures (0 of 6)" for gap in values.gaps)
    resume = _initiative(_report(), "resume")
    assert all(gap.have is None and gap.need is None for gap in resume.gaps)


def test_completion_is_per_initiative_not_per_dimension() -> None:
    report = _report(
        career=CareerProfileCompleteness(
            roles=2, achievements=3, skills=0, testimonials=0
        )
    )
    assert _initiative(report, "resume").complete
    assert not _initiative(report, "evidence").complete


def test_people_gaps_use_followed_denominator() -> None:
    report = _report(
        people=[
            PersonCompleteness(
                name="A", company=None, linked=True, log_entries=1, has_pov_card=True
            ),
            PersonCompleteness(
                name="B", company=None, linked=False, log_entries=0, has_pov_card=False
            ),
        ]
    )
    people = _initiative(report, "people")
    labels = [gap.label for gap in people.gaps]
    assert "followed people without a point-of-view card (1 of 2)" in labels
    assert "followed people with nothing logged (1 of 2)" in labels


def test_next_action_always_present_no_blank_slate() -> None:
    # Empty workspace: next_actions() leads with job criteria.
    assert initiative_readout(_report()).next_action.title == "Set your job criteria"
    # Full workspace: nothing outstanding, still prompted — no blank slate.
    full = _report(
        career=CareerProfileCompleteness(
            roles=1, achievements=1, skills=1, testimonials=1
        ),
        job_criteria=JobCriteriaCompleteness(exists=True),
        values=ValuesCompleteness(
            captures=9, subtypes=4, min_items=6, min_subtypes=3, profile_built=True
        ),
        opportunities=OpportunityCompleteness(assessed=1),
    )
    action = initiative_readout(full).next_action
    assert action.title == "Choose what to work on next"
    assert action.how


def test_interview_gaps_carry_real_cap() -> None:
    report = _report(
        interview=[
            InterviewCompleteness(subtype="values_pro", category="Values", count=6, cap=6),
            InterviewCompleteness(subtype="values_con", category="Values", count=2, cap=6),
        ]
    )
    initiative = _initiative(report, "self-description")
    assert "values_pro: 6 of 6" in initiative.present
    assert any(gap.label == "values_con (2 of 6)" for gap in initiative.gaps)


def test_renderers_show_where_you_are_and_next() -> None:
    report = _report()
    markdown = render_completeness_markdown(report)
    assert "## Where you are" in markdown
    assert "### Who you are" in markdown
    assert "### How you present" in markdown
    assert "### Progress and activities" in markdown
    assert "**Next:** Set your job criteria" in markdown
    page = render_completeness_html(report)
    assert "Where you are" in page
    assert "Who you are" in page
    assert "Next: Set your job criteria" in page


def test_companies_do_not_seed_an_initiative() -> None:
    # Companies are context for people, not an initiative of their own in
    # slice 1; the readout must not invent one.
    report = _report(
        companies=[
            CompanyCompleteness(
                name="Acme",
                people_watched=1,
                documents=0,
                pov_cards=0,
                missing_pov_cards=1,
            )
        ]
    )
    slugs = [
        i.slug for d in initiative_readout(report).dimensions for i in d.initiatives
    ]
    assert "companies" not in slugs
