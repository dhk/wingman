"""Profile claims from a call transcript, one confirmed quote at a time (#394).

#134's second criterion: mine a filed call for the user's own career
evidence. Three rules carry over from slice 1 (#134) and one is new:

- Only the Transcript tab is quotable, and only one speaker's own turns
  (`quotable_turns`). Gemini's Summary and Next steps are a model's
  paraphrase, never evidence.
- The speaker is named by the user. Labels are generated and can be wrong
  ("Chuck Norris" for Chuck Patel), so nothing here guesses which label is
  the user: the caller passes it, after the user said which one is them.
- Every quote is checked verbatim against that speaker's turns
  (`_validate_evidence`, RFC-026) and cites the filed transcript, so a
  citation resolves to something a person can read.
- New (owner's choice, 2026-12-31): nothing reaches the profile until the
  user confirms each claim's quote. Transcribed speech is not clean text
  ("postgress", "most surgery" for Mohs surgery, "sorry so sorry" eleven
  times), and a verbatim quote of a transcription error is a claim the
  person never made in those words. So every claim waits as a proposal,
  quotes that look damaged are flagged, and the user confirms, rewords the
  claim, or rejects it. The quote itself is never edited, because evidence
  is what the source says; a claim whose quote misstates them is rejected
  and can be captured in their own words instead.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

from wingman.agents.profile_curator import SYSTEM_PROMPT, build_prompt, parse_proposal
from wingman.application.evidence import locate_quote
from wingman.application.ingest import IngestError, RejectedItem, _validate_evidence
from wingman.application.profile_manage import _rerender
from wingman.application.profile_store import persist_items
from wingman.application.resume_formats import extract_resume_text
from wingman.application.transcript import parse_transcript, quotable_turns
from wingman.domain.profile import ProfileItem
from wingman.infrastructure.config import Config
from wingman.infrastructure.storage import Storage
from wingman.providers.base import ModelProvider, ModelRequest

_WORD = re.compile(r"[\w'’]+")
_FILLERS = frozenset({"um", "uh", "erm", "hmm", "mhm"})


def damage_flags(quote: str) -> list[str]:
    """Signs that a quote is transcription damage rather than what was said.

    Deterministic and deliberately narrow: words or short phrases repeated
    back to back ("sorry so sorry so sorry"), and filler words. Misheard words ("postgress") have no reliable tell, which
    is why every quote is confirmed, flagged or not.
    """
    words = [w.casefold() for w in _WORD.findall(quote)]
    flags: list[str] = []
    # A single word needs three in a row ("the the the"): two can be real
    # English ("had had"). A phrase of two or three words said twice in a row
    # ("sorry so sorry so") is already a stutter the recogniser kept.
    for size, times in ((1, 3), (2, 2), (3, 2)):
        for start in range(len(words) - size * times + 1):
            phrase = words[start : start + size]
            if all(
                words[start + size * k : start + size * (k + 1)] == phrase for k in range(1, times)
            ):
                flags.append(f'repeats "{" ".join(phrase)}" back to back')
                break
        if flags:
            break
    fillers = sorted({w for w in words if w in _FILLERS})
    if fillers:
        flags.append("filler words: " + ", ".join(fillers))
    return flags


@dataclass(frozen=True)
class ClaimProposal:
    proposal_id: str
    speaker: str
    item: ProfileItem
    flags: tuple[str, ...]

    @property
    def short_id(self) -> str:
        return self.proposal_id[:8]


def _filed_transcript(reviewed_hash: str, config: Config, storage: Storage) -> tuple[str, str]:
    """(source_record_id, text) of a transcript already filed with ingest_transcript."""
    record = storage.get_source_record_by_hash(reviewed_hash.strip())
    if record is None or record.source_type != "transcript":
        raise IngestError(
            "no filed transcript with that review hash; file it first with ingest_transcript, "
            "then pass the same review hash. Nothing was proposed."
        )
    path = Path(record.source_locator)
    if not path.is_absolute():
        path = config.data_dir / path
    return record.record_id, extract_resume_text(path)


def propose_claims(
    reviewed_hash: str,
    speaker: str,
    config: Config,
    storage: Storage,
    provider: ModelProvider,
) -> tuple[list[ClaimProposal], list[RejectedItem]]:
    """Extract claims from one speaker's turns and hold each for confirmation."""
    record_id, text = _filed_transcript(reviewed_hash, config, storage)
    transcript = parse_transcript(text)
    turns = quotable_turns(transcript, speaker)
    if not turns:
        labels = sorted({turn.speaker for turn in transcript.turns})
        raise IngestError(
            f"no turns by {speaker!r} in that transcript; its speaker labels are: "
            f"{', '.join(labels) or '(none)'}. Nothing was proposed."
        )
    spoken = "\n\n".join(turn.text for turn in turns)
    framed = (
        "The text below is what one person said on a recorded call, transcribed by "
        "machine. Extract only what they state about their own career, quoting their "
        "words exactly as transcribed.\n\n" + spoken
    )
    response = provider.complete(ModelRequest(system=SYSTEM_PROMPT, prompt=build_prompt(framed)))
    proposal = parse_proposal(response.text)
    record = storage.get_source_record(record_id)
    assert record is not None
    held: list[ClaimProposal] = []
    rejected: list[RejectedItem] = []
    for proposed in proposal.items:
        # Checked against the speaker's own turns only, so a quote of anyone
        # else in the call, or of Gemini's notes, is rejected here.
        result = _validate_evidence(proposed, spoken, record)
        if isinstance(result, RejectedItem):
            rejected.append(result)
            continue
        # Matching ignores whitespace, so a quote could stitch the end of one
        # turn to the start of the next: words never said together. Each
        # quote has to sit inside one turn.
        stitched = next(
            (
                span.quote
                for span in result.evidence
                if not any(locate_quote(span.quote, turn.text) for turn in turns)
            ),
            None,
        )
        if stitched is not None:
            rejected.append(
                RejectedItem(
                    name=result.name,
                    reason=f"quote runs across two turns of the call: {stitched[:80]!r}",
                )
            )
            continue
        item = result.model_copy(update={"extracted_by": f"{response.provider}/{response.model}"})
        flags: list[str] = []
        for span in item.evidence:
            flags.extend(damage_flags(span.quote))
        proposal_id = str(uuid4())
        storage.add_transcript_claim_proposal(
            proposal_id, record_id, speaker.strip(), item.model_dump_json()
        )
        held.append(ClaimProposal(proposal_id, speaker.strip(), item, tuple(flags)))
    return held, rejected


def pending_claims(storage: Storage) -> list[ClaimProposal]:
    out = []
    for proposal_id, _record, speaker, payload in storage.list_transcript_claim_proposals():
        item = ProfileItem.model_validate_json(payload)
        flags = [flag for span in item.evidence for flag in damage_flags(span.quote)]
        out.append(ClaimProposal(proposal_id, speaker, item, tuple(flags)))
    return out


def _one(ref: str, storage: Storage) -> ClaimProposal:
    wanted = ref.strip().lower()
    matches = (
        [c for c in pending_claims(storage) if c.proposal_id.startswith(wanted)] if wanted else []
    )
    if not matches:
        raise IngestError(f"no pending claim with id {ref!r}; nothing was changed.")
    if len(matches) > 1:
        raise IngestError(f"{ref!r} matches {len(matches)} pending claims; use more characters.")
    return matches[0]


def confirm_claim(
    ref: str, config: Config, storage: Storage, name: str = "", detail: str = ""
) -> str:
    """Store one confirmed claim and say what became of it.

    name/detail reword the claim; the quote never changes. The career
    artifacts are re-rendered afterwards, as every other profile write does.
    A claim that clashes with an existing one of the same name is stored as
    a conflict, and the message says so rather than calling it added.
    """
    claim = _one(ref, storage)
    item = claim.item
    if name.strip():
        item = item.model_copy(update={"name": name.strip()})
    if detail.strip():
        item = item.model_copy(update={"detail": detail.strip()})
    counts = persist_items([item], storage)
    storage.set_transcript_claim_status(claim.proposal_id, "confirmed")
    _rerender(config, storage)
    label = f"{item.kind.value}: {item.name}"
    if counts.conflicts:
        return (
            f"Stored as a conflict: your profile already has a {label} with a different "
            f"detail. Settle it with profile_manage action='resolve' (CLI: wingman profile "
            f"resolve) on item {item.item_id[:8]}; until then assessments use the existing one."
        )
    if counts.updated:
        return f"Updated your profile: {label}, replacing the earlier claim from this call."
    if counts.evidence_merged:
        return f"Already in your profile: {label}. The call's quote was added as more evidence."
    if counts.skipped_duplicates:
        return f"Already in your profile: {label}. Nothing changed."
    return f"Added to your profile: {label}."


def reject_claim(ref: str, storage: Storage) -> ClaimProposal:
    claim = _one(ref, storage)
    storage.set_transcript_claim_status(claim.proposal_id, "rejected")
    return claim


def render_claims(claims: list[ClaimProposal], rejected: list[RejectedItem] | None = None) -> str:
    if not claims and not rejected:
        return "No transcript claims are waiting for confirmation."
    lines: list[str] = []
    if claims:
        lines.append(
            f"{len(claims)} claim(s) wait for confirmation. Nothing is in the profile yet. "
            "Read each quote: it is exactly what the transcript says, errors included."
        )
        for claim in claims:
            item = claim.item
            lines.append("")
            lines.append(f"[{claim.short_id}] {item.kind.value}: {item.name}")
            if item.detail:
                lines.append(f"  {item.detail}")
            for span in item.evidence:
                lines.append(f'  quote ({claim.speaker}): "{span.quote}"')
            for flag in claim.flags:
                lines.append(f"  ⚠ looks like transcription damage: {flag}")
        lines += [
            "",
            (
                "For each: confirm it as is, confirm with your own wording for the claim "
                "(the quote stays as transcribed), or reject it. If a quote misstates what "
                "you said, reject it and capture the fact in your own words instead."
            ),
        ]
    if rejected:
        lines += ["", f"{len(rejected)} proposal(s) were dropped before you saw them:"]
        lines += [f"- {r.name}: {r.reason}" for r in rejected]
    return "\n".join(lines)


__all__ = [
    "ClaimProposal",
    "confirm_claim",
    "damage_flags",
    "pending_claims",
    "propose_claims",
    "reject_claim",
    "render_claims",
]
