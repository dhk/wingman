"""Opportunity entities: a role under consideration and its evidence-mapped assessment."""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from uuid import uuid4

from pydantic import BaseModel, Field

from wingman.domain.profile import EvidenceSpan


class RequirementKind(StrEnum):
    REQUIRED = "required"
    PREFERRED = "preferred"


class FitVerdict(StrEnum):
    MET = "met"
    PARTIAL = "partial"
    GAP = "gap"
    UNKNOWN = "unknown"


class OpportunityStatus(StrEnum):
    """Where a pursuit stands (RFC-076). ASSESSED is the stage every
    opportunity starts at; every other stage is set only by an explicit
    human act through the opportunity journal, never inferred from age,
    pack files, or a model judgment.

    REJECTED and WITHDRAWN are kept apart on purpose: "they said no" and
    "I said no" call for different next moves.
    """

    ASSESSED = "assessed"
    SHORTLISTED = "shortlisted"
    APPLIED = "applied"
    INTERVIEWING = "interviewing"
    OFFER = "offer"
    REJECTED = "rejected"
    WITHDRAWN = "withdrawn"


class OpportunityEvent(BaseModel):
    """One append-only entry in an opportunity's journal (RFC-076, #496).

    A stage change, a working note, or both. The latest event carrying a
    stage is the opportunity's current stage; nothing is ever overwritten,
    so "rejected, then revived after a recruiter called" keeps both events.
    A note is the user's own working words ("draft pack, apply Monday") —
    a decision record, never career evidence: it is not a source record
    and never reaches the profile, an assessment, or a pack.
    """

    event_id: str = Field(default_factory=lambda: str(uuid4()))
    opportunity_id: str
    stage: OpportunityStatus | None = None
    note: str = ""
    happened_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class Requirement(BaseModel):
    """One requirement extracted from a job description, cited to its source."""

    requirement_id: str = Field(default_factory=lambda: str(uuid4()))
    name: str
    detail: str = ""
    kind: RequirementKind
    evidence: list[EvidenceSpan] = Field(min_length=1)


class RequirementAssessment(BaseModel):
    """The fit verdict for one requirement, citing profile items as evidence.

    A met/partial verdict is only valid with at least one resolvable profile
    item ID — deterministic validation downgrades unsupported verdicts to
    unknown rather than presenting polished fiction.
    """

    requirement_id: str
    verdict: FitVerdict
    rationale: str
    evidence_item_ids: list[str] = Field(default_factory=list)
    confidence: float = Field(ge=0.0, le=1.0)


NOT_PUBLISHED = "not published"


class PostingDetails(BaseModel):
    """What the posting itself said, captured when it was assessed (#497).

    Every string is copied verbatim from the posting and checked against it;
    a field the check could not find is None (unknown). comp_band is
    NOT_PUBLISHED when the posting carries no pay at all, which is a fact
    worth keeping, not a gap. fetched_at is set only for postings Wingman
    fetched itself.
    """

    title: str | None = None
    company: str | None = None
    location: str | None = None
    comp_band: str | None = None
    fetched_at: datetime | None = None


class HardFilterVerdict(BaseModel):
    """A posting stopped by one of the person's hard filters at assess time (#500).

    Recorded, not dropped: the clause that fired and the posting's own
    words that broke it, so a listing can say why rather than show a gap.
    """

    clause: str
    quote: str = ""
    judged_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    # Provenance: "provider/model" and the judge's prompt version.
    judged_by: str = ""
    prompt_version: str = ""


class Opportunity(BaseModel):
    """A role under consideration: requirements, fit assessment, status, next action.

    `status` is the stage recorded when the assessment was saved (always
    ASSESSED); the current stage lives in the opportunity journal
    (RFC-076), so re-assessing a role never resets where its pursuit stands.
    """

    opportunity_id: str = Field(default_factory=lambda: str(uuid4()))
    title: str
    source_record_id: str
    status: OpportunityStatus = OpportunityStatus.ASSESSED
    next_action: str
    requirements: list[Requirement]
    assessments: list[RequirementAssessment]
    # None for anything assessed before #497; those are not backfilled.
    posting: PostingDetails | None = None
    # Set when assess stopped at a hard filter (#500): requirements and
    # assessments are then empty, because nothing was scored.
    filtered: HardFilterVerdict | None = None
    # The posting's identity across re-fetches (#499): its normalized URL,
    # '' when it was pasted or uploaded with none. A re-assessment with the
    # same key supersedes this opportunity's current run instead of adding a
    # second opportunity.
    posting_key: str = ""
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    # When the current assessment ran. None for rows saved before #499,
    # where created_at is the only date known.
    assessed_at: datetime | None = None


class AssessmentRun(BaseModel):
    """One assessment of one opportunity, kept whole (#499).

    The opportunity row holds the current run; every run, current or
    superseded, is here, so a re-assessment never overwrites what an
    earlier one said. The two hashes say whether the inputs changed
    between runs: the posting's text and the active profile.
    """

    run_id: str = Field(default_factory=lambda: str(uuid4()))
    opportunity_id: str
    source_record_id: str
    requirements: list[Requirement] = Field(default_factory=list)
    assessments: list[RequirementAssessment] = Field(default_factory=list)
    filtered: HardFilterVerdict | None = None
    posting_hash: str = ""
    profile_fingerprint: str = ""
    # The other two inputs that decide a run (#499 review): the saved job
    # criteria the hard-filter check read ('' when none were read), and
    # whether a full assessment was forced past that check.
    criteria_hash: str = ""
    forced: bool = False
    prompts: str = ""
    # Reconstructed from an opportunity saved before #499, when the inputs
    # were not recorded: such a run cannot say whether inputs changed.
    backfilled: bool = False
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    superseded_by: str | None = None


def count_verdicts(assessments: list[RequirementAssessment]) -> dict[FitVerdict, int]:
    """How many requirement assessments landed at each verdict.

    Pulled out so the fit brief and the opportunity list (#312) count the
    same way instead of two implementations quietly drifting apart.
    """
    return {verdict: sum(1 for a in assessments if a.verdict is verdict) for verdict in FitVerdict}
