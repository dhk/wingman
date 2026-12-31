"""Opportunity summaries: everything assessed, one row each (#312).

A read-only view over opportunities already saved by application.assess,
plus each one's current stage from the opportunity journal (RFC-076) —
an exact fact, set only by an explicit human update.

Packs and answers are linked by ``opportunity_id`` (#498):

- ``pack_composed`` is a lookup: application.pack records the file it
  wrote for the opportunity, so a custom ``--out-dir`` or a later title
  change no longer hides it. It is true while a recorded file still
  exists. A pack composed before #498 was never recorded and reads as
  "no pack" until it is composed again.
- ``answers_linked`` counts answer_bank entries saved with this
  opportunity's ``opportunity_id``: an exact join.
- ``answers_matched`` stays a best-effort approximation, per AGENTS.md
  invariant 9 ("partial truth over polished fiction"): it counts the
  remaining unlinked entries whose free-text ``company``/``role_title``
  loosely match the opportunity. That is a text-similarity guess, not a
  foreign key, and can both over- and under-count, so callers must not
  present it as exact.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from pydantic import BaseModel

from wingman.application.opportunity_lifecycle import current_stage
from wingman.application.similarity import company_key, infer_company_from_title
from wingman.domain.answer import AnswerRecord
from wingman.domain.opportunity import Opportunity, count_verdicts
from wingman.infrastructure.broadcast import permission_problem
from wingman.infrastructure.config import Config
from wingman.infrastructure.storage import Storage


class OpportunitySummary(BaseModel):
    """One row of the opportunity list.

    See the module docstring for which fields are exact
    (opportunity_id, title, verdict_counts, next_action, assessed_at,
    stage, stage_set_at, pack_composed, answers_linked) and
    which are best-effort approximations (company, answers_matched).
    """

    opportunity_id: str
    title: str
    company: str | None
    verdict_counts: dict[str, int]
    next_action: str
    assessed_at: datetime
    stage: str
    stage_set_at: datetime | None
    pack_composed: bool
    answers_matched: int
    answers_linked: int = 0
    # A pack is recorded but this account cannot read where it was written.
    pack_unreadable: bool = False
    # Read off the posting at assess time (#497); None when the role was
    # assessed before that, since old assessments are not backfilled.
    location: str | None = None
    comp_band: str | None = None
    details_captured: bool = False
    # A hard filter stopped the assessment (#500): the clause and the
    # posting's words. Nothing was scored, so verdict_counts is empty.
    filtered_clause: str | None = None
    filtered_quote: str | None = None
    # How many assessments are recorded for it (#499); 0 for a row saved
    # before runs were recorded and not re-assessed since.
    runs: int = 0
    # Set on a row saved before #499 when a newer row is the same fetched
    # posting: that row's 8-character id. Such rows are never merged.
    same_posting_as: str | None = None


def _pack_state(opportunity: Opportunity, storage: Storage) -> tuple[bool, bool]:
    """(composed, unreadable) for the packs recorded for this opportunity (#498).

    composed: a recorded pack file is on disk. unreadable: one is recorded
    where this account cannot look (a custom --out-dir it lost access to).
    Absent is not unreadable (AGENTS.md), and Path.is_file() raises on
    EACCES, so the check goes through permission_problem() first; one
    unreachable pack never takes down the whole listing.
    """
    composed = unreadable = False
    for recorded in storage.list_opportunity_pack_paths(opportunity.opportunity_id):
        path = Path(recorded)
        if permission_problem(path) is not None:
            unreadable = True
            continue
        try:
            composed = composed or path.is_file()
        except OSError:
            unreadable = True
    return composed, unreadable


def _answer_matches(record: AnswerRecord, opportunity: Opportunity, company: str | None) -> bool:
    """Best-effort: does this banked answer look like it belongs to this role?

    Used only for answers saved without an opportunity_id (see module
    docstring): a free-text company/role_title approximation, not a join.
    """
    if record.company and company and company_key(record.company) == company_key(company):
        return True
    if record.role_title:
        title_key = " ".join(opportunity.title.lower().split())
        role_key = " ".join(record.role_title.lower().split())
        if role_key and (role_key in title_key or title_key in role_key):
            return True
    return False


def list_opportunity_summaries(storage: Storage, config: Config) -> list[OpportunitySummary]:
    """One summary per assessed opportunity, in list_opportunities' order.

    Ordering, count, and membership are exactly storage.list_opportunities'
    (ORDER BY created_at) — this never reorders, dedups, or drops entries.
    """
    opportunities = storage.list_opportunities()
    if not opportunities:
        return []
    answers = storage.list_answers()
    runs = storage.count_assessment_runs()
    from wingman.application.assess import _stored_posting_key

    newest_by_key: dict[str, Opportunity] = {}
    keys: dict[str, str] = {}
    for opportunity in opportunities:
        key = _stored_posting_key(opportunity, config, storage)
        keys[opportunity.opportunity_id] = key
        if not key:
            continue
        when = opportunity.assessed_at or opportunity.created_at
        held = newest_by_key.get(key)
        if held is None or when > (held.assessed_at or held.created_at):
            newest_by_key[key] = opportunity
    summaries = []
    for opportunity in opportunities:
        posting = opportunity.posting
        company = (posting.company if posting else None) or infer_company_from_title(
            opportunity.title, storage
        )
        verdict_counts = {
            verdict.value: count
            for verdict, count in count_verdicts(opportunity.assessments).items()
        }
        answers_linked = sum(
            1 for record in answers if record.opportunity_id == opportunity.opportunity_id
        )
        answers_matched = sum(
            1
            for record in answers
            if not record.opportunity_id and _answer_matches(record, opportunity, company)
        )
        pack_composed, pack_unreadable = _pack_state(opportunity, storage)
        events = storage.list_opportunity_events(opportunity.opportunity_id)
        staged = [event for event in events if event.stage is not None]
        summaries.append(
            OpportunitySummary(
                opportunity_id=opportunity.opportunity_id,
                title=opportunity.title,
                company=company,
                verdict_counts=verdict_counts,
                next_action=opportunity.next_action,
                assessed_at=opportunity.assessed_at or opportunity.created_at,
                stage=current_stage(events).value,
                stage_set_at=staged[-1].happened_at if staged else None,
                pack_composed=pack_composed,
                pack_unreadable=pack_unreadable,
                answers_matched=answers_matched,
                answers_linked=answers_linked,
                location=posting.location if posting else None,
                comp_band=posting.comp_band if posting else None,
                details_captured=posting is not None,
                filtered_clause=opportunity.filtered.clause if opportunity.filtered else None,
                filtered_quote=opportunity.filtered.quote if opportunity.filtered else None,
                runs=runs.get(opportunity.opportunity_id, 0),
                same_posting_as=_same_posting_as(opportunity, keys, newest_by_key),
            )
        )
    return summaries


def _same_posting_as(
    opportunity: Opportunity, keys: dict[str, str], newest_by_key: dict[str, Opportunity]
) -> str | None:
    newest = newest_by_key.get(keys.get(opportunity.opportunity_id, ""))
    if newest is None or newest.opportunity_id == opportunity.opportunity_id:
        return None
    return newest.opportunity_id[:8]


def _history(summary: OpportunitySummary) -> str:
    """The re-assessment count and any older duplicate note (#499)."""
    parts = []
    if summary.runs > 1:
        parts.append(f"assessed {summary.runs} times")
    if summary.same_posting_as:
        parts.append(f"older row for the same posting as {summary.same_posting_as}")
    return f"  ({'; '.join(parts)})" if parts else ""


def render_opportunity_listing(summaries: list[OpportunitySummary]) -> str:
    """One line per opportunity, ending with a total count (mirrors people_list).

    answers_matched renders as an approximate count (``~N (approx)``)
    beside the exact linked count — see the module docstring for why it
    can be wrong.
    """
    if not summaries:
        return (
            "No assessed opportunities yet — run 'wingman assess <job.md>' or assess_job_url first."
        )
    lines = []
    for summary in summaries:
        where = f" @ {summary.company}" if summary.company else ""
        if summary.filtered_clause is not None:
            said = f' (posting: "{summary.filtered_quote}")' if summary.filtered_quote else ""
            lines.append(
                f"{summary.title}{where}  FILTERED: {summary.filtered_clause}{said}"
                f"  assessed {summary.assessed_at.date().isoformat()}{_history(summary)}"
                f"  ({summary.opportunity_id[:8]})"
            )
            continue
        counts = " ".join(f"{key}:{value}" for key, value in summary.verdict_counts.items())
        if summary.pack_composed:
            pack = "pack composed"
        elif summary.pack_unreadable:
            pack = "pack recorded, but this account cannot read where it was written"
        else:
            pack = "no pack recorded"
        since = f" since {summary.stage_set_at.date().isoformat()}" if summary.stage_set_at else ""
        if summary.details_captured:
            place = f"  {summary.location}" if summary.location else ""
            pay = f"  pay: {summary.comp_band or 'unknown'}"
        else:
            place, pay = "", "  pay: not captured (assessed before #497)"
        lines.append(
            f"{summary.title}{where}{place}{pay}  stage: {summary.stage}{since}  [{counts}]"
            f"  next: {summary.next_action}"
            f"  assessed {summary.assessed_at.date().isoformat()}{_history(summary)}  {pack}"
            f"  answers: {summary.answers_linked} linked, ~{summary.answers_matched} (approx)"
            f"  ({summary.opportunity_id[:8]})"
        )
    filtered = sum(1 for summary in summaries if summary.filtered_clause is not None)
    suffix = f" ({filtered} filtered by a hard filter)" if filtered else ""
    lines.append(f"{len(summaries)} opportunities{suffix}.")
    return "\n".join(lines)
