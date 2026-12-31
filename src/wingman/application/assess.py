"""Job-description assessment: the Phase 2 slice.

Two model steps, each bracketed by deterministic validation:
read/hash/persist SourceRecord -> hard-filter check (#500) -> requirement
extraction -> quote validation ->
fit assessment -> evidence-ID validation (met/partial without resolvable
profile evidence is downgraded to unknown) -> persist Opportunity -> fit brief.

The brief also carries the stored WORK-view value profile when one exists
(#356, RFC-066) — how this person wants to work, cited to their own
captures. It is read after the assessment and never enters a prompt: see
`reporting.fit_brief` for why an inferred axis must not become the evidence
a requirement is judged on.
"""

from __future__ import annotations

import hashlib
import re
import shutil
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from pydantic import BaseModel

from wingman.agents.opportunity_analyst import (
    ASSESSMENT_PROMPT_VERSION,
    ASSESSMENT_SYSTEM_PROMPT,
    REQUIREMENTS_PROMPT_VERSION,
    REQUIREMENTS_SYSTEM_PROMPT,
    build_assessment_prompt,
    build_requirements_prompt,
    parse_assessments,
    parse_requirements,
)
from wingman.application.evidence import fold_whitespace
from wingman.application.ingest import IngestError, RejectedItem
from wingman.application.job_scoring import ScoredOpening, judge_posting, load_criteria
from wingman.application.pov import CORPUS_PERSON_ID
from wingman.application.values import new_captures_since
from wingman.domain import SourceRecord
from wingman.domain.extraction import ProposedPosting
from wingman.domain.opportunity import (
    NOT_PUBLISHED,
    AssessmentRun,
    FitVerdict,
    HardFilterVerdict,
    Opportunity,
    PostingDetails,
    Requirement,
    RequirementAssessment,
)
from wingman.domain.profile import EvidenceSpan, ItemStatus, ProfileItem
from wingman.domain.source_record import derive_document_key
from wingman.domain.values import ValueView
from wingman.infrastructure.config import Config
from wingman.infrastructure.logs import get_logger
from wingman.infrastructure.storage import Storage
from wingman.providers.base import ModelProvider, ModelRequest
from wingman.reporting.fit_brief import render_fit_brief

_logger = get_logger("application.assess")


class AssessReport(BaseModel):
    opportunity_id: str
    source_record_id: str
    source_reused: bool
    title: str
    requirements: int
    rejected_requirements: list[RejectedItem]
    verdicts: dict[str, int]
    downgraded: list[str]
    next_action: str
    # None when a hard filter stopped the assessment: no brief is written,
    # because nothing was scored (#500).
    brief_json_path: Path | None
    brief_md_path: Path | None
    models: dict[str, str]
    filtered: HardFilterVerdict | None = None
    # Why no hard filter was checked, when none was: no saved criteria, or
    # the caller forced a full assessment. Empty when the check ran.
    filter_note: str = ""


def _read_job(job_path: Path) -> str:
    if job_path.suffix.lower() == ".pdf":
        # A posting saved from the browser when the site blocks fetches (#517).
        from wingman.application.resume_formats import pdf_text

        try:
            data = job_path.read_bytes()
        except OSError as exc:
            raise IngestError(
                f"could not read {job_path} ({exc}). Nothing was assessed; "
                "check the path and re-run 'wingman assess'."
            ) from exc
        text = pdf_text(data, job_path.name)
        if not text.strip():
            raise IngestError(f"{job_path} has no readable text. Nothing was assessed.")
        return text
    try:
        text = job_path.read_text(encoding="utf-8")
    except OSError as exc:
        raise IngestError(
            f"could not read {job_path} ({exc}). Nothing was assessed; "
            "check the path and re-run 'wingman assess'."
        ) from exc
    except UnicodeDecodeError as exc:
        raise IngestError(
            f"{job_path} is not UTF-8 text ({exc}). Nothing was assessed; "
            "convert the job description to Markdown or plain text first."
        ) from exc
    if not text.strip():
        raise IngestError(f"{job_path} is empty. Nothing was assessed.")
    return text


def _persist_source(
    job_path: Path, text: str, config: Config, storage: Storage
) -> tuple[SourceRecord, bool]:
    content_hash = hashlib.sha256(text.encode("utf-8")).hexdigest()
    existing = storage.get_source_record_by_hash(content_hash)
    if existing is not None:
        return existing, True
    resolved = job_path.resolve()
    if resolved.is_relative_to(config.inbox_dir.resolve()):
        stored = resolved
    else:
        stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S")
        stored = config.inbox_dir / f"{stamp}-{content_hash[:8]}-{job_path.name}"
        shutil.copy2(resolved, stored)
    record = SourceRecord(
        source_type="job_description",
        source_locator=str(stored.relative_to(config.data_dir.resolve()))
        if stored.is_relative_to(config.data_dir.resolve())
        else str(stored),
        content_hash=content_hash,
        document_key=derive_document_key(job_path.name),
    )
    storage.add_source_record(record)
    return record, False


def _job_title(text: str, job_path: Path) -> str:
    for line in text.splitlines():
        stripped = line.strip().lstrip("#").strip()
        if stripped:
            return stripped
    return job_path.stem


# fetch_job_posting names each page it archives by the moment it fetched it.
# The name, not the source record, carries the fetch time: a re-fetch of an
# unchanged page reuses the first record (same content hash), and writing the
# time into the page would change the hash and break that reuse.
_FETCHED_NAME = re.compile(r"^(\d{8}T\d{12})-job-posting\.md$")


def _fetched_at(job_path: Path, text: str) -> datetime | None:
    """When fetch_job_posting fetched this page, or None if it did not (#497)."""
    match = _FETCHED_NAME.match(job_path.name)
    if match is None or not text.lstrip().startswith("Source: https://"):
        return None
    return datetime.strptime(match.group(1) + "+0000", "%Y%m%dT%H%M%S%f%z")


def _posting_details(
    proposed: ProposedPosting | None, text: str, fetched_at: datetime | None
) -> PostingDetails:
    """Keep only details found verbatim in the posting (#497).

    A value the model gave that is not in the text is dropped to None
    (unknown), never stored as fact. A pay band the model explicitly reported
    absent (comp_band: null) becomes NOT_PUBLISHED, which is a fact about the
    posting; a band it never answered about stays unknown.
    """
    folded = fold_whitespace(text).lower()

    def verbatim(value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        return value.strip() if fold_whitespace(value).lower() in folded else None

    proposed = proposed or ProposedPosting()
    band = proposed.comp_band
    if band is not None:
        # A blank string is no answer, so verbatim() leaves it unknown.
        comp_band = verbatim(band)
    elif "comp_band" in proposed.model_fields_set:
        # The model said, explicitly (comp_band: null), that no pay is stated.
        comp_band = NOT_PUBLISHED
    else:
        # No answer at all (no posting object, or no comp_band key): unknown.
        comp_band = None
    return PostingDetails(
        title=verbatim(proposed.title),
        company=verbatim(proposed.company),
        location=verbatim(proposed.location),
        comp_band=comp_band,
        fetched_at=fetched_at,
    )


def _extract_requirements(
    text: str,
    record: SourceRecord,
    provider: ModelProvider,
    fetched_at: datetime | None = None,
) -> tuple[list[Requirement], list[RejectedItem], str, PostingDetails]:
    response = provider.complete(
        ModelRequest(system=REQUIREMENTS_SYSTEM_PROMPT, prompt=build_requirements_prompt(text))
    )
    proposal = parse_requirements(response.text)
    requirements: list[Requirement] = []
    rejected: list[RejectedItem] = []
    # Verbatim modulo whitespace (RFC-026): job postings arrive hard-wrapped.
    folded_text = fold_whitespace(text)
    for proposed in proposal.requirements:
        blank = any(not quote.strip() for quote in proposed.quotes)
        missing = [
            quote
            for quote in proposed.quotes
            if quote.strip() and fold_whitespace(quote) not in folded_text
        ]
        if blank or missing:
            reason = (
                "empty evidence quote"
                if blank
                else f"evidence quote not found verbatim in source: {missing[0][:80]!r}"
            )
            rejected.append(RejectedItem(name=proposed.name, reason=reason))
            continue
        requirements.append(
            Requirement(
                name=proposed.name,
                detail=proposed.detail,
                kind=proposed.kind,
                evidence=[
                    EvidenceSpan(source_record_id=record.record_id, quote=quote)
                    for quote in proposed.quotes
                ],
            )
        )
    posting = _posting_details(proposal.posting, text, fetched_at)
    return requirements, rejected, f"{response.provider}/{response.model}", posting


def _validate_assessments(
    raw_text: str, requirements: list[Requirement], items: list[ProfileItem]
) -> tuple[list[RequirementAssessment], list[str]]:
    """Deterministic evidence-ID validation and abstention enforcement."""
    proposal = parse_assessments(raw_text)
    known_requirements = {r.requirement_id for r in requirements}
    known_items = {i.item_id for i in items}
    adjustments: list[str] = []
    by_requirement: dict[str, RequirementAssessment] = {}

    for proposed in proposal.assessments:
        if proposed.requirement_id not in known_requirements:
            adjustments.append(
                f"dropped assessment for unknown requirement_id {proposed.requirement_id!r}"
            )
            continue
        if proposed.requirement_id in by_requirement:
            adjustments.append(
                f"dropped duplicate assessment for requirement {proposed.requirement_id}; "
                "kept the first"
            )
            continue
        valid_ids = [i for i in proposed.evidence_item_ids if i in known_items]
        invalid_ids = [i for i in proposed.evidence_item_ids if i not in known_items]
        verdict = proposed.verdict
        rationale = proposed.rationale
        if invalid_ids:
            adjustments.append(
                f"removed invented evidence ID(s) {invalid_ids} from requirement "
                f"{proposed.requirement_id}"
            )
        if verdict in (FitVerdict.MET, FitVerdict.PARTIAL) and not valid_ids:
            adjustments.append(
                f"downgraded {verdict.value!r} to 'unknown' for requirement "
                f"{proposed.requirement_id}: no resolvable profile evidence"
            )
            verdict = FitVerdict.UNKNOWN
            rationale = f"{rationale} [downgraded: no resolvable profile evidence]".strip()
        by_requirement[proposed.requirement_id] = RequirementAssessment(
            requirement_id=proposed.requirement_id,
            verdict=verdict,
            rationale=rationale,
            evidence_item_ids=valid_ids,
            confidence=proposed.confidence,
        )

    for requirement in requirements:
        if requirement.requirement_id not in by_requirement:
            adjustments.append(
                f"requirement {requirement.requirement_id} was not assessed by the model; "
                "recorded as unknown"
            )
            by_requirement[requirement.requirement_id] = RequirementAssessment(
                requirement_id=requirement.requirement_id,
                verdict=FitVerdict.UNKNOWN,
                rationale="Not assessed by the model.",
                confidence=0.0,
            )
    return [by_requirement[r.requirement_id] for r in requirements], adjustments


def _next_action(assessments: list[RequirementAssessment]) -> str:
    gaps = sum(1 for a in assessments if a.verdict is FitVerdict.GAP)
    unknowns = sum(1 for a in assessments if a.verdict is FitVerdict.UNKNOWN)
    if unknowns:
        return (
            f"Resolve {unknowns} unknown requirement(s): ingest more evidence "
            "(wingman ingest) or note the answer, then re-run 'wingman assess'."
        )
    if gaps:
        return f"Decide whether {gaps} gap(s) are disqualifying or addressable before pursuing."
    return "Requirements look covered — decide whether to pursue this role."


# Statuses a job board answers with when it refuses an automated reader
# rather than when the posting is missing (#517).
_BLOCKED_STATUSES = frozenset({401, 403, 429, 503})

# Phrases a bot-protection interstitial shows in place of the page: whole
# phrases an interstitial uses, never a bare word like "captcha" that a real
# posting can contain ("build CAPTCHA integrations"). Checked only on short
# pages, so a long posting quoting one is never mistaken for a block.
_BOT_CHECK_MARKERS = (
    "just a moment...",
    "attention required! | cloudflare",
    "verify you are human",
    "verifying you are human",
    "checking your browser before accessing",
    "checking if the site connection is secure",
    "enable javascript and cookies to continue",
)
_BOT_CHECK_MAX_CHARS = 1500


def _looks_like_a_bot_check(text: str) -> bool:
    if len(text) > _BOT_CHECK_MAX_CHARS:
        return False
    lowered = text.lower()
    return any(marker in lowered for marker in _BOT_CHECK_MARKERS)


def _blocked_notice(url: str, what: str) -> str:
    """What a blocked fetch tells the user: that it happened, and the way
    round it that needs no automated fetch at all (#517)."""
    from urllib.parse import urlparse

    host = urlparse(url).hostname or url
    return (
        f"{host} blocked Wingman from reading this posting ({what}); its bot protection "
        "turns away automated fetches. Nothing was assessed. To assess it anyway: open "
        f"{url} in your own browser, save the page as a PDF (Print, then Save as PDF), "
        "and assess that file: 'wingman assess <file>.pdf', or the assess_job_file tool."
    )


def fetch_job_posting(url: str, config: Config, fetcher: object = None) -> Path:
    """Fetch a job posting page into the inbox as assessable text (RFC-024).

    One explicit, user-invoked HTTPS GET (RFC-009 shape); the page is
    reduced to its visible text and archived under inbox/ so the original
    fetch stays the provenance record. A page with no extractable text
    (login wall, JS-only) fails visibly.
    """
    from wingman.application.research import extract_page
    from wingman.infrastructure.fetch import FetchError, fetch_url_final

    url = url.strip()
    if not url.startswith("https://"):
        raise IngestError(f"only https:// postings are fetched (RFC-009); got {url!r}")
    try:
        if callable(fetcher):
            data, final_url = fetcher(url), url
        else:
            data, final_url = fetch_url_final(url)
    except FetchError as exc:
        if exc.status in _BLOCKED_STATUSES:
            raise IngestError(_blocked_notice(url, f"HTTP {exc.status}")) from exc
        raise IngestError(f"could not fetch the posting: {exc}. Nothing was assessed.") from exc
    # Job boards (Greenhouse observed, #97) redirect expired postings to an
    # error page with HTTP 200: the body is then the whole board index, and
    # assessing it would be confidently wrong. The final URL is the tell.
    if "error=true" in final_url:
        raise IngestError(
            f"{url} redirected to {final_url} — the job board reports this "
            "posting as closed or missing. Nothing was assessed."
        )
    text, _links = extract_page(data, url)
    text = text.strip()
    if _looks_like_a_bot_check(text):
        raise IngestError(_blocked_notice(url, "a bot check page"))
    if len(text) < 200:
        raise IngestError(
            f"{url} yielded almost no readable text ({len(text)} chars) — likely a "
            "login wall or a JavaScript-only page. Save the posting as a file and "
            "run 'wingman assess <file>' instead."
        )
    config.inbox_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%f")
    path = config.inbox_dir / f"{stamp}-job-posting.md"
    path.write_text(f"Source: {url}\n\n{text}\n", encoding="utf-8")
    return path


_SOURCE_LINE = re.compile(r"\ASource: (https://\S+)\s*\n")
_TRACKING_PARAM = re.compile(r"^(utm_[a-z]+|gh_src|source|ref|lever-source.*)$", re.IGNORECASE)


def posting_key(text: str) -> str:
    """A fetched posting's identity across re-fetches (#499): its normalized URL.

    Read from the 'Source:' line fetch_job_posting writes. Scheme and host
    are lower-cased, the fragment, a trailing slash and tracking parameters
    are dropped; any other query parameter (some boards put the job id
    there) is kept. '' for a posting with no source line: pasted or
    uploaded text has no identity beyond its own content.
    """
    from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

    match = _SOURCE_LINE.match(text)
    if match is None:
        return ""
    parts = urlsplit(match.group(1))
    query = [(k, v) for k, v in parse_qsl(parts.query) if not _TRACKING_PARAM.match(k)]
    path = parts.path.rstrip("/") or "/"
    return urlunsplit(("https", parts.netloc.lower(), path, urlencode(sorted(query)), ""))


def _posting_hash(text: str) -> str:
    """The posting's words without the fetch's own Source line, whitespace folded."""
    body = _SOURCE_LINE.sub("", text, count=1)
    return hashlib.sha256(fold_whitespace(body).encode("utf-8")).hexdigest()


def profile_fingerprint(items: list[ProfileItem]) -> str:
    """One hash of the active profile an assessment read (#499)."""
    payload = "\n".join(item.model_dump_json() for item in sorted(items, key=lambda i: i.item_id))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _stored_posting_key(opportunity: Opportunity, config: Config, storage: Storage) -> str:
    """The stored key, or for a row saved before #499 the key of its archived text."""
    if opportunity.posting_key:
        return opportunity.posting_key
    record = storage.get_source_record(opportunity.source_record_id)
    if record is None:
        return ""
    path = Path(record.source_locator)
    if not path.is_absolute():
        path = config.data_dir / path
    try:
        with path.open(encoding="utf-8") as handle:
            return posting_key(handle.readline() + "\n")
    except (OSError, UnicodeDecodeError):
        return ""


def _find_existing(
    record: SourceRecord, key: str, config: Config, storage: Storage
) -> Opportunity | None:
    """The opportunity this assessment re-assesses, if any (#499).

    The same source record first. Otherwise, for a fetched posting, the
    newest opportunity whose posting has the same key: a re-fetch whose text
    changed is still the same job, so it supersedes rather than duplicates.
    """
    same_record = storage.find_opportunity_by_source(record.record_id)
    if same_record is not None or not key:
        return same_record
    matches = [
        opportunity
        for opportunity in storage.list_opportunities()
        if _stored_posting_key(opportunity, config, storage) == key
    ]
    return max(matches, key=lambda o: o.assessed_at or o.created_at) if matches else None


@dataclass
class _Lineage:
    """Everything a run records about its inputs (#499)."""

    key: str
    posting_hash: str
    fingerprint: str
    criteria_hash: str = ""
    forced: bool = False


def _save_with_run(
    opportunity: Opportunity,
    existing: Opportunity | None,
    lineage: _Lineage,
    prompts: str,
    storage: Storage,
) -> Opportunity:
    """Save the opportunity as current and append the run to its history (#499)."""
    now = datetime.now(UTC)
    update: dict[str, object] = {"posting_key": lineage.key, "assessed_at": now}
    if existing is not None:
        update |= {"opportunity_id": existing.opportunity_id, "created_at": existing.created_at}
    opportunity = opportunity.model_copy(update=update)
    if existing is not None and not storage.list_assessment_runs(existing.opportunity_id):
        # A row from before #499: keep what it said as the first run, so the
        # re-assessment below has something to be compared with.
        storage.record_assessment_run(
            AssessmentRun(
                opportunity_id=existing.opportunity_id,
                source_record_id=existing.source_record_id,
                requirements=existing.requirements,
                assessments=existing.assessments,
                filtered=existing.filtered,
                backfilled=True,
                created_at=existing.assessed_at or existing.created_at,
            )
        )
    storage.save_opportunity(opportunity)
    storage.record_assessment_run(
        AssessmentRun(
            opportunity_id=opportunity.opportunity_id,
            source_record_id=opportunity.source_record_id,
            requirements=opportunity.requirements,
            assessments=opportunity.assessments,
            filtered=opportunity.filtered,
            posting_hash=lineage.posting_hash,
            profile_fingerprint=lineage.fingerprint,
            criteria_hash=lineage.criteria_hash,
            forced=lineage.forced,
            prompts=prompts,
            created_at=now,
        )
    )
    return opportunity


def _readable_criteria(config: Config) -> str | None:
    """The saved criteria, or an IngestError the assess surfaces already report."""
    try:
        return load_criteria(config)
    except (OSError, UnicodeDecodeError) as exc:
        raise IngestError(
            f"the job criteria file could not be read ({exc}), so the hard filters could "
            "not be checked. Nothing was assessed. Fix the file, or ask for a full "
            "assessment to skip the check."
        ) from exc


def _record_filtered(
    record: SourceRecord,
    reused: bool,
    title: str,
    judged: ScoredOpening,
    existing: Opportunity | None,
    lineage: _Lineage,
    storage: Storage,
) -> AssessReport:
    """Save a filtered verdict in place of an assessment (#500)."""
    verdict = HardFilterVerdict(
        clause=judged.hard_filter_clause,
        quote=judged.hard_filter_quote,
        judged_by=judged.judged_by,
        prompt_version=judged.prompt_version,
    )
    quoted = f' The posting says: "{verdict.quote}".' if verdict.quote else ""
    next_action = (
        f"Filtered by your hard filter: {verdict.clause}.{quoted} "
        "Assess it in full only if this is the exception."
    )
    opportunity = Opportunity(
        title=title,
        source_record_id=record.record_id,
        next_action=next_action,
        requirements=[],
        assessments=[],
        filtered=verdict,
    )
    opportunity = _save_with_run(opportunity, existing, lineage, verdict.prompt_version, storage)
    _logger.info(
        "assess source=%s reused=%s title=%r filtered=%r", record.record_id, reused, title, verdict
    )
    return AssessReport(
        opportunity_id=opportunity.opportunity_id,
        source_record_id=record.record_id,
        source_reused=reused,
        title=title,
        requirements=0,
        rejected_requirements=[],
        verdicts={},
        downgraded=[],
        next_action=next_action,
        brief_json_path=None,
        brief_md_path=None,
        models={"synthesize_balanced": verdict.judged_by, "prompts": verdict.prompt_version},
        filtered=verdict,
    )


def assess_job(
    job_path: Path,
    config: Config,
    storage: Storage,
    extract_provider: ModelProvider,
    assess_provider: ModelProvider,
    *,
    force: bool = False,
) -> AssessReport:
    items = [i for i in storage.list_profile_items() if i.status is ItemStatus.ACTIVE]
    if not items:
        raise IngestError(
            "the career profile is empty, so there is nothing to assess against. "
            "Nothing was changed; run 'wingman ingest <resume.md>' first."
        )
    text = _read_job(job_path)
    record, reused = _persist_source(job_path, text, config, storage)
    title = _job_title(text, job_path)
    key = posting_key(text)
    existing = _find_existing(record, key, config, storage)
    lineage = _Lineage(key, _posting_hash(text), profile_fingerprint(items), forced=force)

    # The same hard filters the overnight judge applies, before the two
    # costlier calls (#500). A posting that fails one is recorded, not
    # dropped, so a listing can say why. `force` skips the check, for the
    # user who wants a full assessment anyway.
    # Read only when the check runs, so a forced assessment never depends on
    # the criteria file being readable.
    criteria = None if force else _readable_criteria(config)
    if criteria:
        lineage.criteria_hash = hashlib.sha256(criteria.encode("utf-8")).hexdigest()
    filter_note = ""
    if force:
        filter_note = "Hard filters were not checked: a full assessment was asked for."
    elif not criteria:
        filter_note = "Hard filters were not checked: no job criteria are saved yet."
    else:
        try:
            judged = judge_posting(text, criteria, assess_provider)
        except IngestError as exc:
            raise IngestError(
                f"the hard-filter check failed ({exc}). The source record was preserved; "
                "nothing else was changed. Re-run to retry, or ask for a full assessment "
                "to skip the check."
            ) from exc
        if judged.filtered:
            return _record_filtered(
                record, reused, judged.title.strip() or title, judged, existing, lineage, storage
            )

    requirements, rejected, extract_model, posting = _extract_requirements(
        text, record, extract_provider, _fetched_at(job_path, text)
    )
    if not requirements:
        raise IngestError(
            "no requirements survived evidence validation. The source record was "
            "preserved; the opportunity was not created. Re-run 'wingman assess' to retry."
        )

    response = assess_provider.complete(
        ModelRequest(
            system=ASSESSMENT_SYSTEM_PROMPT,
            prompt=build_assessment_prompt(requirements, items),
        )
    )
    assessments, adjustments = _validate_assessments(response.text, requirements, items)

    opportunity = Opportunity(
        title=title,
        source_record_id=record.record_id,
        next_action=_next_action(assessments),
        requirements=requirements,
        assessments=assessments,
        posting=posting,
    )
    prompts = f"{REQUIREMENTS_PROMPT_VERSION}+{ASSESSMENT_PROMPT_VERSION}"
    opportunity = _save_with_run(opportunity, existing, lineage, prompts, storage)

    models = {
        "extract_fast": extract_model,
        "synthesize_balanced": f"{response.provider}/{response.model}",
        "prompts": f"{REQUIREMENTS_PROMPT_VERSION}+{ASSESSMENT_PROMPT_VERSION}",
    }
    # The work-view value profile, when the workspace has one (#356,
    # RFC-066). Read AFTER the assessment, and never passed to a model:
    # this is a rendering concern, so a missing profile can never change a
    # verdict, and an inferred axis can never become the evidence a
    # requirement was judged on. CORPUS_PERSON_ID because assessing a job
    # is always about the owner — a coached persona's own work profile
    # belongs to their coaching surfaces, not to the owner's fit brief.
    work_profile = storage.get_value_profile(CORPUS_PERSON_ID, ValueView.WORK)
    work_new_captures = new_captures_since(storage, work_profile) if work_profile is not None else 0
    brief_json, brief_md = render_fit_brief(
        opportunity,
        items,
        config,
        models,
        work_profile=work_profile,
        work_new_captures=work_new_captures,
    )

    verdict_counts: dict[str, int] = {}
    for assessment in assessments:
        verdict_counts[assessment.verdict.value] = (
            verdict_counts.get(assessment.verdict.value, 0) + 1
        )
    _logger.info(
        "assess source=%s reused=%s title=%r requirements=%d rejected=%d verdicts=%s"
        " adjustments=%d models=%s",
        record.record_id,
        reused,
        title,
        len(requirements),
        len(rejected),
        verdict_counts,
        len(adjustments),
        models,
    )
    return AssessReport(
        opportunity_id=opportunity.opportunity_id,
        source_record_id=record.record_id,
        source_reused=reused,
        title=title,
        requirements=len(requirements),
        rejected_requirements=rejected,
        verdicts=verdict_counts,
        downgraded=adjustments,
        next_action=opportunity.next_action,
        brief_json_path=brief_json,
        brief_md_path=brief_md,
        models=models,
        filter_note=filter_note,
    )


def render_assess_result(report: AssessReport) -> str:
    """What an assess call returns: the fit brief, or the filtered verdict (#500)."""
    if report.filtered is not None:
        quoted = f'\nThe posting says: "{report.filtered.quote}"' if report.filtered.quote else ""
        return (
            f"Not assessed: {report.title} fails your hard filter "
            f'"{report.filtered.clause}".{quoted}\n\n'
            "No requirements were scored and no model call beyond the filter check was made. "
            "It is recorded as filtered, with this reason, and shows in the opportunity list. "
            "To assess it in full anyway, ask again with force=true "
            "('wingman assess --force' on the CLI)."
        )
    assert report.brief_md_path is not None
    brief = Path(report.brief_md_path).read_text(encoding="utf-8")
    return f"{report.filter_note}\n\n{brief}" if report.filter_note else brief
