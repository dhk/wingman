"""Initiatives: where a person is, in the ontology they navigate by.

Design: docs/COMPLETION-DESIGN.md (Dave, Dec 31, 2026). Three completion
models — "How complete are you?", "What can you do next?", "What can you
do with this?" — over three dimensions a person can navigate instinctively:

- Who you are (values, evidence, self-description)
- How you present (résumé, publishing, briefing doc, LinkedIn)
- Progress and activities (networking, contacting old friends, reviewing
  jobs, weekly commitments)

Completion lives at the initiative level, not the dimension level: a
résumé for one role may be complete while résumé and evidence for another
role are not. Dimensions are where initiatives sit, not things that fill
up. Gaps are named; counts appear only where a real denominator exists
(the values floor, the interview cap — contracts the code enforces, per
AGENTS.md invariant 9). This is a guideline to help somebody understand
where they are in the process, not physics: no percentages, no score.

Slice 1 is read-only derivation. Initiatives are seeded from what already
exists in the workspace (values, evidence, résumé, criteria, people,
opportunities) and computed from the CompletenessReport — no new data
collection, no stored state, nothing to migrate. Person-declared and
system-proposed initiatives (acceptance gating tracking), unlocks
("what can you do with this?"), and the weekly commit-three mode are
later slices; the model here is shaped so they land as additions.

No blank slate (the Figma principle): the readout always carries a next
action. When next_actions() has nothing outstanding, the readout still
prompts — a person always knows what they can do next, or is prompted.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel

from wingman.application.completeness import CompletenessReport, NextAction, next_actions

Dimension = Literal["who_you_are", "how_you_present", "progress_and_activities"]

DIMENSION_TITLES: dict[Dimension, str] = {
    "who_you_are": "Who you are",
    "how_you_present": "How you present",
    "progress_and_activities": "Progress and activities",
}

DIMENSION_ORDER: tuple[Dimension, ...] = (
    "who_you_are",
    "how_you_present",
    "progress_and_activities",
)


class Gap(BaseModel):
    """One named thing missing from an initiative.

    `have`/`need` are set only where a real denominator exists — a floor
    or cap the code enforces. Everywhere else the gap is a sentence, not
    a fraction: inventing a denominator to fill a progress bar is exactly
    the polished fiction invariant 9 forbids.
    """

    name: str
    have: int | None = None
    need: int | None = None

    @property
    def label(self) -> str:
        if self.have is not None and self.need is not None:
            return f"{self.name} ({self.have} of {self.need})"
        return self.name


class Initiative(BaseModel):
    """One tracked piece of work and where it stands.

    `origin` records how the initiative came to be. Slice 1 seeds every
    initiative from existing workspace state ("seeded"); later slices add
    "declared" (the person named it) and "proposed" (the system suggested
    it, tracking only once accepted).
    """

    slug: str
    title: str
    dimension: Dimension
    origin: Literal["seeded", "declared", "proposed"] = "seeded"
    present: list[str] = []
    gaps: list[Gap] = []

    @property
    def complete(self) -> bool:
        return not self.gaps


class DimensionReadout(BaseModel):
    dimension: Dimension
    title: str
    initiatives: list[Initiative]


class InitiativeReadout(BaseModel):
    """The whole readout: three dimensions, and always a next action."""

    dimensions: list[DimensionReadout]
    next_action: NextAction


def _values_initiative(report: CompletenessReport) -> Initiative:
    values = report.values
    present: list[str] = []
    gaps: list[Gap] = []
    if values.captures:
        present.append(
            f"{values.captures} captures across {values.subtypes} "
            f"kind{'s' if values.subtypes != 1 else ''}"
        )
    if values.captures < values.min_items:
        gaps.append(
            Gap(name="value captures", have=values.captures, need=values.min_items)
        )
    if values.subtypes < values.min_subtypes:
        gaps.append(
            Gap(name="kinds of capture", have=values.subtypes, need=values.min_subtypes)
        )
    if values.profile_built:
        present.append("values profile built")
    elif values.ready:
        gaps.append(Gap(name="values profile not built yet — enough captures to infer it"))
    return Initiative(
        slug="values",
        title="Your values",
        dimension="who_you_are",
        present=present,
        gaps=gaps,
    )


def _evidence_initiative(report: CompletenessReport) -> Initiative:
    career = report.career
    present: list[str] = []
    gaps: list[Gap] = []
    for count, noun in (
        (career.achievements, "achievement"),
        (career.skills, "skill"),
    ):
        if count:
            present.append(f"{count} {noun}{'s' if count != 1 else ''}")
        else:
            gaps.append(Gap(name=f"no {noun}s captured yet"))
    if career.testimonials:
        present.append(
            f"{career.testimonials} testimonial{'s' if career.testimonials != 1 else ''}"
        )
    else:
        gaps.append(Gap(name="nothing in anyone else's words — no testimonials yet"))
    return Initiative(
        slug="evidence",
        title="Your evidence",
        dimension="who_you_are",
        present=present,
        gaps=gaps,
    )


def _interview_initiative(report: CompletenessReport) -> Initiative:
    present: list[str] = []
    gaps: list[Gap] = []
    for row in report.interview:
        if row.count >= row.cap:
            present.append(f"{row.subtype}: {row.count} of {row.cap}")
        elif row.count:
            gaps.append(Gap(name=row.subtype, have=row.count, need=row.cap))
        else:
            gaps.append(Gap(name=f"{row.subtype} not started", have=0, need=row.cap))
    return Initiative(
        slug="self-description",
        title="How you describe yourself",
        dimension="who_you_are",
        present=present,
        gaps=gaps,
    )


def _resume_initiative(report: CompletenessReport) -> Initiative:
    career = report.career
    present: list[str] = []
    gaps: list[Gap] = []
    if career.roles:
        present.append(f"{career.roles} role{'s' if career.roles != 1 else ''} on record")
    else:
        gaps.append(Gap(name="no roles on record — no résumé or CV captured yet"))
    if career.achievements:
        present.append("achievements to draw on")
    else:
        gaps.append(Gap(name="no achievements to put under the roles"))
    return Initiative(
        slug="resume",
        title="Your résumé",
        dimension="how_you_present",
        present=present,
        gaps=gaps,
    )


def _criteria_initiative(report: CompletenessReport) -> Initiative:
    if report.job_criteria.exists:
        return Initiative(
            slug="job-criteria",
            title="What you're looking for",
            dimension="progress_and_activities",
            present=["job criteria set — openings are scored against them"],
        )
    return Initiative(
        slug="job-criteria",
        title="What you're looking for",
        dimension="progress_and_activities",
        gaps=[Gap(name="job criteria not set — openings arrive unscored")],
    )


def _people_initiative(report: CompletenessReport) -> Initiative:
    present: list[str] = []
    gaps: list[Gap] = []
    followed = len(report.people)
    if followed:
        present.append(f"{followed} {'person' if followed == 1 else 'people'} followed")
        missing_pov = sum(1 for person in report.people if not person.has_pov_card)
        if missing_pov:
            gaps.append(
                Gap(
                    name="followed people without a point-of-view card",
                    have=followed - missing_pov,
                    need=followed,
                )
            )
        silent = sum(1 for person in report.people if person.log_entries == 0)
        if silent:
            gaps.append(
                Gap(
                    name="followed people with nothing logged",
                    have=followed - silent,
                    need=followed,
                )
            )
    else:
        gaps.append(Gap(name="nobody followed yet"))
    return Initiative(
        slug="people",
        title="People you're in touch with",
        dimension="progress_and_activities",
        present=present,
        gaps=gaps,
    )


def _opportunities_initiative(report: CompletenessReport) -> Initiative:
    assessed = report.opportunities.assessed
    if assessed:
        return Initiative(
            slug="opportunities",
            title="Roles you're reviewing",
            dimension="progress_and_activities",
            present=[f"{assessed} opportunit{'y' if assessed == 1 else 'ies'} assessed"],
        )
    return Initiative(
        slug="opportunities",
        title="Roles you're reviewing",
        dimension="progress_and_activities",
        gaps=[Gap(name="no opportunities assessed yet")],
    )


# The prompt that stands when nothing is outstanding. No blank slate: a
# finished board is an invitation to choose the next initiative, not an
# empty page. Wording offers doors, never a default shortlist (Dec 23
# onboarding decision).
_NO_BLANK_SLATE = NextAction(
    title="Choose what to work on next",
    why=(
        "Everything seeded from your workspace is in place. The next move is "
        "yours to pick: a role to aim at, a person to reconnect with, or "
        "something to publish."
    ),
    how="say: what could I do with what I have?",
)


def initiative_readout(report: CompletenessReport) -> InitiativeReadout:
    """Seed initiatives from existing state and group them by dimension.

    Pure derivation from the report — same posture as next_actions():
    deterministic, no model, no storage, nothing written. The next action
    is next_actions()'s first entry when there is one (so operator
    actions keep their ranking and attribution), and the no-blank-slate
    prompt otherwise. It is never absent.
    """
    initiatives = [
        _values_initiative(report),
        _evidence_initiative(report),
        _interview_initiative(report),
        _resume_initiative(report),
        _criteria_initiative(report),
        _people_initiative(report),
        _opportunities_initiative(report),
    ]
    dimensions = [
        DimensionReadout(
            dimension=dimension,
            title=DIMENSION_TITLES[dimension],
            initiatives=[i for i in initiatives if i.dimension == dimension],
        )
        for dimension in DIMENSION_ORDER
    ]
    actions = next_actions(report)
    return InitiativeReadout(
        dimensions=dimensions,
        next_action=actions[0] if actions else _NO_BLANK_SLATE,
    )
