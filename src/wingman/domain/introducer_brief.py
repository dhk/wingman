"""A one-page briefing doc for an introducer ("Who is Dave").

The reader already knows the person; what they lack is the values and
positioning that make an introduction land. Generation therefore only
*proposes* candidate items drawn from material already in the workspace
(profile evidence, interview captures, the answer bank). Nothing renders
until the person has walked the candidates and approved each one, and an
exclusion is a standing rule: the same item is never re-proposed on
regeneration. The tool never shares or sends the result.

A future, separate surface ("help me introduce X to Y" — an overlap
matrix for a named person) is deliberately not this.
"""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime

from pydantic import BaseModel, Field

SECTIONS = ("bluf", "background")


def candidate_id(source_ref: str, text: str) -> str:
    """Stable id for a candidate, so exclusions survive regeneration."""
    digest = hashlib.sha256(f"{source_ref}\n{text}".encode()).hexdigest()
    return digest[:12]


class BriefCandidate(BaseModel):
    candidate_id: str
    section: str  # one of SECTIONS
    label: str
    text: str
    source_ref: str  # provenance: profile item / answer id, or "derived"


class IntroducerBriefState(BaseModel):
    """Review state, kept across regenerations.

    `excluded` is the standing rule set. `approved`/`edits` record the
    person's verdicts; rendering reads only these, never the raw
    candidate list, so unapproved material cannot leak into the doc.
    """

    excluded: list[str] = Field(default_factory=list)
    approved: list[str] = Field(default_factory=list)
    edits: dict[str, str] = Field(default_factory=dict)
    updated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


__all__ = ["SECTIONS", "BriefCandidate", "IntroducerBriefState", "candidate_id"]
