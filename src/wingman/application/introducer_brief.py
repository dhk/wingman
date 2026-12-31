"""Propose, review, and render the introducer briefing doc.

Deterministic and model-free, like `gap_map`: candidates are assembled
from records already in the workspace, each carrying its source ref, so
the person reviewing can see exactly where every line came from. The
calling assistant runs the AskUserQuestion walk; this module returns the
review packet, records verdicts, and renders only approved material.
"""

from __future__ import annotations

from wingman.application.ingest import IngestError
from wingman.domain.introducer_brief import (
    BriefCandidate,
    IntroducerBriefState,
    candidate_id,
)
from wingman.domain.profile import ItemStatus, ProfileItemKind
from wingman.infrastructure.storage import Storage

_MAX_BLUF = 6
_MAX_BACKGROUND = 8
_MAX_TEXT = 280


def _clean(text: str) -> str:
    text = " ".join(text.split())
    return text if len(text) <= _MAX_TEXT else text[: _MAX_TEXT - 1].rstrip() + "…"


def _candidate(section: str, label: str, text: str, source_ref: str) -> BriefCandidate:
    text = _clean(text)
    return BriefCandidate(
        candidate_id=candidate_id(source_ref, text),
        section=section,
        label=label,
        text=text,
        source_ref=source_ref,
    )


def propose_candidates(storage: Storage, name: str = "") -> list[BriefCandidate]:
    """Candidate items from profile, interview captures, and the answer bank.

    Excluded candidates (standing rules) are filtered out here, so a
    regeneration never re-proposes what the person already refused.
    """
    state = storage.get_introducer_brief_state()
    excluded = set(state.excluded)
    items = [
        item
        for item in storage.list_profile_items()
        if item.status is ItemStatus.ACTIVE and item.persona_id is None
    ]
    roles = [i for i in items if i.kind is ProfileItemKind.ROLE]
    current = next((r for r in roles if not r.ended), roles[0] if roles else None)
    skills = [i for i in items if i.kind is ProfileItemKind.SKILL]
    achievements = [i for i in items if i.kind is ProfileItemKind.ACHIEVEMENT]
    values = [i for i in items if i.value_statement.strip()]

    candidates: list[BriefCandidate] = []
    who = name.strip() or "They"
    if current is not None:
        role_text = current.title or current.name
        at = f" at {current.company}" if current.company else ""
        candidates.append(
            _candidate(
                "bluf",
                "Who they are",
                f"{who} is {role_text}{at}.",
                f"profile:{current.item_id}",
            )
        )
        candidates.append(
            _candidate(
                "bluf",
                "One-liner to lift verbatim",
                f"“I'm {role_text}{at}, and I'm looking for the next place "
                "that work matters most.”",
                f"derived:one-liner:{current.item_id}",
            )
        )
    if skills:
        top = ", ".join(skill.name for skill in skills[:4])
        candidates.append(
            _candidate(
                "bluf",
                "Intro shapes that fit",
                f"Introductions that fit: conversations about {top}.",
                "derived:skills:" + ",".join(s.item_id for s in skills[:4]),
            )
        )
    for answer in storage.list_answers()[:3]:
        candidates.append(
            _candidate(
                "bluf",
                "What they're looking for",
                answer.answer,
                f"answer:{answer.answer_id}",
            )
        )
    for item in values[:4]:
        candidates.append(
            _candidate(
                "background",
                "Values, in their words",
                item.value_statement,
                f"profile:{item.item_id}",
            )
        )
    for item in achievements[:4]:
        text = item.detail or item.name
        candidates.append(_candidate("background", "Evidence", text, f"profile:{item.item_id}"))
    for answer in storage.list_answers()[3:5]:
        candidates.append(
            _candidate(
                "background",
                "Positioning, from the answer bank",
                answer.answer,
                f"answer:{answer.answer_id}",
            )
        )

    seen: set[str] = set()
    kept: list[BriefCandidate] = []
    counts = {"bluf": 0, "background": 0}
    caps = {"bluf": _MAX_BLUF, "background": _MAX_BACKGROUND}
    for candidate in candidates:
        if candidate.candidate_id in excluded or candidate.candidate_id in seen:
            continue
        if counts[candidate.section] >= caps[candidate.section]:
            continue
        seen.add(candidate.candidate_id)
        counts[candidate.section] += 1
        kept.append(candidate)
    return kept


def render_review_packet(candidates: list[BriefCandidate], introducer: str = "") -> str:
    """The AskUserQuestion walk, as a packet for the calling assistant."""
    if not candidates:
        return (
            "Nothing to propose yet: the workspace holds no profile, interview, "
            "or answer-bank material to build a briefing from, or everything "
            "proposed so far has been excluded. Capture some evidence first."
        )
    for_whom = f" for {introducer}" if introducer.strip() else ""
    lines = [
        f"Introducer briefing{for_whom} — review before anything is shareable.",
        (
            "Walk the person through EVERY candidate below with AskUserQuestion "
            "where the client supports it: Include / Exclude / Edit. Show the "
            "exact text and its source. Excluding is a standing rule — the item "
            "will not be proposed again. Then record the verdicts with "
            "action='decide'. Render nothing they have not approved."
        ),
        "",
    ]
    for section, heading in (("bluf", "BLUF bullets"), ("background", "Backgrounder")):
        group = [c for c in candidates if c.section == section]
        if not group:
            continue
        lines.append(f"## {heading}")
        for candidate in group:
            lines.append(
                f"- [{candidate.candidate_id}] {candidate.label}: {candidate.text} "
                f"(source: {candidate.source_ref})"
            )
        lines.append("")
    return "\n".join(lines).rstrip()


def apply_decisions(
    storage: Storage, decisions: str, candidates: list[BriefCandidate]
) -> IntroducerBriefState:
    """Record include/exclude/edit verdicts.

    `decisions` is one verdict per line: `<candidate_id>=include`,
    `<candidate_id>=exclude`, or `<candidate_id>=edit:<replacement text>`.
    Unknown ids are refused rather than silently dropped — a verdict
    about an item that was never proposed means the packet and the
    record have drifted apart.
    """
    known = {c.candidate_id for c in candidates}
    state = storage.get_introducer_brief_state()
    approved = set(state.approved)
    excluded = set(state.excluded)
    edits = dict(state.edits)
    for raw in decisions.splitlines():
        line = raw.strip()
        if not line:
            continue
        cid, sep, verdict = line.partition("=")
        cid, verdict = cid.strip(), verdict.strip()
        if not sep or cid not in known:
            raise IngestError(
                f"unknown candidate in verdict {line!r}; use an id from the "
                "review packet, as '<id>=include|exclude|edit:<text>'."
            )
        if verdict == "include":
            approved.add(cid)
            excluded.discard(cid)
        elif verdict == "exclude":
            excluded.add(cid)
            approved.discard(cid)
            edits.pop(cid, None)
        elif verdict.startswith("edit:"):
            text = _clean(verdict.removeprefix("edit:"))
            if not text:
                raise IngestError(f"edit for {cid} has no replacement text.")
            edits[cid] = text
            approved.add(cid)
            excluded.discard(cid)
        else:
            raise IngestError(
                f"unknown verdict {verdict!r} for {cid}; use include, exclude, or edit:<text>."
            )
    new_state = IntroducerBriefState(
        excluded=sorted(excluded), approved=sorted(approved), edits=edits
    )
    storage.save_introducer_brief_state(new_state)
    return new_state


def render_brief(
    candidates: list[BriefCandidate], state: IntroducerBriefState, name: str = ""
) -> str:
    """The one-page doc. Only approved candidates render — by construction."""
    approved = [c for c in candidates if c.candidate_id in set(state.approved)]
    if not approved:
        return (
            "Nothing approved yet, so there is no briefing to share. Run "
            "action='propose', walk the review packet with the person, and "
            "record verdicts with action='decide' first."
        )
    title = f"# Who is {name.strip()}?" if name.strip() else "# Briefing"
    lines = [title, ""]
    bluf = [c for c in approved if c.section == "bluf"]
    background = [c for c in approved if c.section == "background"]
    for candidate in bluf:
        lines.append(f"- {state.edits.get(candidate.candidate_id, candidate.text)}")
    if background:
        lines.extend(["", "## Background", ""])
        for candidate in background:
            lines.append(state.edits.get(candidate.candidate_id, candidate.text))
            lines.append("")
    return "\n".join(lines).rstrip() + "\n"


__all__ = [
    "apply_decisions",
    "propose_candidates",
    "render_brief",
    "render_review_packet",
]
