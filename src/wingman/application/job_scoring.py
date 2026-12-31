"""Job interest scoring (RFC-035): the criteria doc decides, with evidence.

Three auditable layers. **Recall** is deterministic today — the jobish
links a research diff surfaces, capped — with embedding ranking engaged
only when candidates exceed the judge budget: vectors recall, they never
decide. **Judgment** is a model pass against `job-criteria.md`, the
human-editable workspace document that is the source of truth for what
the user cares about: a posting that violates a hard filter never becomes
an action regardless of score, and every surviving score carries quotes
verified verbatim-modulo-whitespace against the posting (RFC-026
discipline — an unverifiable quote is dropped, visibly). **Learning**
belongs to the user: scored openings carry RFC-031 triage keys, and
criteria edits are proposed in conversation behind a confirmation gate,
never applied silently.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

from pydantic import BaseModel, Field, ValidationError

from wingman.application.evidence import fold_whitespace
from wingman.application.ingest import IngestError
from wingman.infrastructure.config import Config
from wingman.infrastructure.logs import get_logger
from wingman.infrastructure.storage import Storage
from wingman.providers.base import ModelProvider, ModelRequest
from wingman.providers.embeddings import EmbeddingError, EmbeddingProvider

_logger = get_logger("application.job_scoring")

CRITERIA_FILENAME = "job-criteria.md"
JUDGE_PROMPT_VERSION = "job-judge-v3"
# Recall and judge budgets per company per overnight run: enough to cover a
# normal careers-page diff, small enough that a bulk repost can't burn the
# night's tokens. Overflow is reported, never silent (RFC-031 discipline),
# and — since #481 — never lost either: OpeningScores.pending names exactly
# the links this budget skipped (never fetched, or fetched but never
# judged), and the caller (focus.py) persists that list as still-pending so
# the next run's scoring sees these links again regardless of what the
# research snapshot's baseline has already absorbed them into.
# Raised from 8/4 (#480): a hiring-burst company (22 links in one run) was
# routinely burning its entire fetch budget.
MAX_FETCHED_PER_COMPANY = 50
MAX_JUDGED_PER_COMPANY = 20
_MIN_POSTING_CHARS = 200
_MAX_QUOTES = 3
_MAX_REASONS = 3
# Ashby-hosted postings (#486) never server-render posting text to a plain
# GET -- the body is a JS shell, so the length check below would otherwise
# misreport every one of them as a login wall. Ashby publishes a public,
# unauthenticated job-board API per org that lists every open job with a
# plain-text description; verified live against jobs.ashbyhq.com/notion.
_ASHBY_JOB_URL_RE = re.compile(r"^https://jobs\.ashbyhq\.com/(?P<org>[^/?#]+)/(?P<job_id>[^/?#]+)")

# Shared with focus.py's overnight diff path (#488): a link is worth judging
# against job-criteria.md only if it looks jobish. One list, so the overnight
# "new links" filter and the full-board sweep below can never drift apart.
JOBISH_KEYWORDS = ("job", "career", "opening", "position", "role")

# The full-board sweep (#488) is deliberately NOT bounded by
# MAX_FETCHED_PER_COMPANY/MAX_JUDGED_PER_COMPANY -- that budget exists to
# keep the automatic overnight run cheap, and the sweep is the opposite: a
# user-triggered, explicitly-more-expensive pass over EVERY current link,
# the RFC-018 "explicitly asked, allowed to be slower" reasoning. It still
# needs some ceiling -- a malformed or enormous careers page could otherwise
# queue thousands of fetch+judge model calls from one invocation -- so this
# is a distinctly-named sanity cap, never the overnight budget silently
# reapplied, and firing it is always reported (RFC-031 visible-suppression
# discipline).
SWEEP_LINK_CAP = 300


def criteria_path(config: Config) -> Path:
    return config.data_dir / CRITERIA_FILENAME


def load_criteria(config: Config) -> str | None:
    """The criteria document's text, or None when absent or empty."""
    path = criteria_path(config)
    if not path.exists():
        return None
    text = path.read_text(encoding="utf-8").strip()
    return text or None


def save_criteria(config: Config, text: str) -> Path:
    """Write the criteria document — the user's confirmed words, verbatim."""
    if not text.strip():
        raise IngestError(
            "the criteria text is empty — nothing was saved. "
            "An empty document would filter nothing and score everything."
        )
    path = criteria_path(config)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text.strip() + "\n", encoding="utf-8")
    _logger.info("criteria saved chars=%d", len(text))
    return path


# The interview loop: one question set, used for seeding AND for periodic
# review, so the criteria doc never fossilizes. Each area is (name, prompt);
# every surface — the MCP packet, the CLI, the digest nudge — reads this one
# list, so revising the questions is one edit.
INTERVIEW_AREAS: list[tuple[str, str]] = [
    (
        "Hard filters",
        (
            "The never-mind-how-good-it-sounds constraints: location/remote "
            "requirements, minimum seniority or scope, comp floor, industries "
            "you will not touch."
        ),
    ),
    (
        "Role families",
        (
            "The 2-3 shapes of job you would actually take. Describe the work, "
            "not the title — titles lie."
        ),
    ),
    (
        "Strong attractors",
        (
            "What makes you lean in when you see it: technologies, problem "
            "domains, company stage, team shape — whatever it really is."
        ),
    ),
    (
        "Anti-signals",
        (
            "Phrases or facts in a posting that make you close the tab even when "
            "everything else fits. Be blunt; similarity can never learn this."
        ),
    ),
    (
        "Tie-breaker",
        (
            "When two plausible jobs compete for your attention, what wins: "
            "comp, mission, people, growth, low chaos?"
        ),
    ),
]

# When the doc is this old, the digest nudges a review. The nudge is an
# ordinary RFC-031 action (key: criteria-review): snoozing it sets the
# user's own cadence, muting it turns the loop off — their call, not ours.
REVIEW_EVERY_DAYS = 30


def criteria_modified_at(config: Config) -> datetime | None:
    """When the criteria doc was last saved, or None when absent."""
    path = criteria_path(config)
    if not path.exists():
        return None
    return datetime.fromtimestamp(path.stat().st_mtime, tz=UTC)


def criteria_age_days(config: Config) -> int | None:
    """Whole days since the criteria doc was last saved, or None when absent."""
    modified = criteria_modified_at(config)
    if modified is None:
        return None
    return max(0, (datetime.now(UTC) - modified).days)


def criteria_sections(text: str) -> list[tuple[str, str]]:
    """(heading, body) pairs from the doc's own '## ' headings (#489).

    The interview flow (INTERVIEW_AREAS) writes headed sections — 'Hard
    filters', 'Wants', and so on — but a doc edited by hand may carry none.
    Content before the first heading, or a headingless doc entirely, is one
    section under the file's own name, so a standing preference stated in
    plain prose is still reachable rather than silently unsearchable.
    """
    sections: list[tuple[str, list[str]]] = []
    title = CRITERIA_FILENAME
    body: list[str] = []
    for line in text.splitlines():
        if line.startswith("## "):
            if body:
                sections.append((title, body))
            title = line[3:].strip() or CRITERIA_FILENAME
            body = []
        else:
            body.append(line)
    sections.append((title, body))
    return [
        (section_title, joined)
        for section_title, section_body in sections
        if (joined := "\n".join(section_body).strip())
    ]


def criteria_review_due(config: Config, every_days: int = REVIEW_EVERY_DAYS) -> int | None:
    """The doc's age when a review is due, else None (absent docs get the
    seeding hint from the scoring path instead, not a review nudge)."""
    age = criteria_age_days(config)
    return age if age is not None and age >= every_days else None


def render_interview(config: Config) -> str:
    """The interview packet: current doc plus the five areas, for either
    seeding (no doc yet) or periodic review (doc shown, area by area)."""
    current = load_criteria(config)
    age = criteria_age_days(config)
    lines: list[str] = []
    if current is None:
        lines.append("Job criteria interview — SEEDING (no job-criteria.md yet).")
        lines.append(
            "Hybrid seeding — do not make the user re-teach what the record "
            "already holds. Before drafting, pull citations from "
            "career_profile, evidence, and the interview captures (values "
            "corrections especially). Draft role families, strong attractors, "
            "and anti-signals from that record: every proposed line carries "
            "its citation, anything beyond the source is labeled inference, "
            "and a line you cannot cite becomes a question to ask, never a "
            "draft claim. Ask hard filters and the tie-breaker fresh — "
            "location/remote, comp floor, minimum scope, industries they "
            "will not touch, and what wins between good options cannot be "
            "inferred honestly. Walk the five areas below one at a time; "
            "the user corrects drafts and answers fresh questions in their "
            "own words."
        )
    else:
        stamp = f"last updated {age} day(s) ago" if age is not None else "age unknown"
        lines.append(f"Job criteria interview — REVIEW ({stamp}).")
        lines.append("Current document:")
        lines.append("---")
        lines.append(current)
        lines.append("---")
        lines.append(
            "Walk the five areas below one at a time: read what the current "
            "document says about the area, ask what changed, offer Keep / Update."
        )
    for number, (name, prompt) in enumerate(INTERVIEW_AREAS, start=1):
        lines.append(f"{number}. {name} — {prompt}")
    lines.append(
        "When every area is done: draft the full revised document, show it, "
        "iterate until the user confirms the wording, then call "
        "job_criteria(action='save'). Save nothing without confirmation."
    )
    if current is None:
        lines.append(
            "End with an earned readout: what they built (criteria in their "
            "confirmed words), what it unlocks (openings and companies can "
            "now be screened against it), the next step with its time cost, "
            "and permission to stop and resume later."
        )
    return "\n".join(lines)


class ScoredOpening(BaseModel):
    """One judged posting: score, the criteria reasoning, verified quotes."""

    url: str
    company: str
    title: str = ""
    score: int = Field(default=0, ge=0, le=100)
    hard_filter_failed: str = ""
    # The clause alone and the posting's own words that broke it, kept apart
    # so assess can record each (#500); hard_filter_failed joins the two.
    hard_filter_clause: str = ""
    hard_filter_quote: str = ""
    # Which model judged it and under which prompt (AGENTS.md provenance),
    # "provider/model" and JUDGE_PROMPT_VERSION.
    judged_by: str = ""
    prompt_version: str = ""
    reasons: list[str] = Field(default_factory=list)
    quotes: list[str] = Field(default_factory=list)

    @property
    def filtered(self) -> bool:
        return bool(self.hard_filter_failed)


class BudgetDrop(BaseModel):
    company: str
    url: str
    stage: str  # fetch | judge
    budget: int
    reason: str = "budget"


class OpeningScores(BaseModel):
    """Everything one company's jobish links produced this run."""

    scored: list[ScoredOpening] = Field(default_factory=list)  # judge survivors, best first
    filtered: list[ScoredOpening] = Field(default_factory=list)  # hard-filter failures
    notes: list[str] = Field(default_factory=list)  # fetch failures, budget overflow
    # Input links that got no outcome at all this run because the fetch or
    # judge budget cut them off first — never fetched, or fetched but never
    # judged. Distinct from a fetch/judge failure (those DID get an attempt
    # and are reported in notes instead): a budget skip is the one case the
    # caller must keep pending rather than treat as resolved (#481).
    pending: list[str] = Field(default_factory=list)
    drops: list[BudgetDrop] = Field(default_factory=list)


JUDGE_SYSTEM_PROMPT = (
    "You judge whether ONE job posting matches ONE person's written job criteria. "
    "The criteria document is the only authority: do not reward qualities it does not ask for. "
    "Return ONLY a JSON object: "
    '{"title": string (the role title as posted), '
    '"score": integer 0-100 (how well the posting matches the weighted wants), '
    '"wants_score": integer 0-100 (the same match with every hard filter ignored), '
    '"hard_filter_failed": string (the criteria clause this posting violates, or "" if none), '
    '"hard_filter_quote": string (copied EXACTLY from the posting: the words that violate '
    'that clause, or "" if none), '
    '"hard_filter_pay": null, or for a numeric pay limit {"floor": number (the limit in the '
    'criteria clause, whole units), "floor_currency": ISO code or null, "floor_period": '
    '"hour"|"month"|"year" or null, "posted_min": number or null, "posted_max": number or '
    "null (the figures the QUOTE states for the pay component the clause limits; base "
    'salary is not equity or bonus), "currency": ISO code or null, "period": '
    '"hour"|"month"|"year" or null}, '
    f'"reasons": array of at most {_MAX_REASONS} short strings, each naming the criteria clause '
    "it applies, "
    f'"quotes": array of at most {_MAX_QUOTES} strings copied EXACTLY from the posting text '
    "that drove the score}. "
    "If any hard filter is violated, name it, quote the posting words that violate it, and "
    "give score 0. A hard filter fires only on what the posting states, never on a guess "
    "about it. When the posting publishes a range for a numeric limit, compare the end of "
    "the range most favourable to the person: for a pay floor, the TOP of the range. A wide "
    "range means the level is still open, not that the offer will land low. If the posting "
    "does not state enough to decide a hard filter, it is not violated: say so in a reason. "
    "For a pay limit, quote the whole published figure or range, and give a currency or "
    "period only when the text states it or plainly implies it (a six-figure salary is per "
    'year); a bare "$" for a role outside the US is not USD: use null when unsure. '
    "Never invent quotes."
)


def build_judge_prompt(criteria: str, posting: str) -> str:
    return (
        f"THE PERSON'S JOB CRITERIA:\n\n{criteria}\n\n"
        f"THE JOB POSTING:\n\n{posting}\n\n"
        "Judge the posting against the criteria. JSON only."
    )


class _HardFilterPay(BaseModel):
    """The judge's structured reading of a numeric pay limit (#717).

    Every figure is checked against the words the judge quoted, and the
    floor against the clause; currencies and periods are compared only when
    both sides state one. Nothing here is parsed out of free text.
    """

    floor: float | None = None
    floor_currency: str | None = None
    floor_period: str | None = None
    posted_min: float | None = None
    posted_max: float | None = None
    currency: str | None = None
    period: str | None = None


class _Judgment(BaseModel):
    title: str = ""
    score: int = 0
    wants_score: int | None = None
    hard_filter_failed: str = ""
    hard_filter_quote: str = ""
    hard_filter_pay: _HardFilterPay | None = None
    reasons: list[str] = Field(default_factory=list)
    quotes: list[str] = Field(default_factory=list)


def _parse_judgment(model_text: str) -> _Judgment:
    from wingman.agents._json import extract_json_block

    try:
        return _Judgment.model_validate(extract_json_block(model_text))
    except (ValueError, ValidationError) as exc:
        raise IngestError(f"the judge's output is not valid judgment JSON: {exc}") from exc


def judge_posting(
    posting: str, criteria: str, provider: ModelProvider, url: str = "", company: str = ""
) -> ScoredOpening:
    """One model judgment, bracketed by deterministic validation.

    The score is clamped; quotes that do not appear verbatim-modulo-
    whitespace in the posting are dropped with a visible note rather than
    presented as evidence (RFC-026 — polished fiction is worse than a gap).
    """
    response = provider.complete(
        ModelRequest(system=JUDGE_SYSTEM_PROMPT, prompt=build_judge_prompt(criteria, posting))
    )
    judgment = _parse_judgment(response.text)
    folded = fold_whitespace(posting)
    quotes: list[str] = []
    dropped = 0
    for quote in judgment.quotes[:_MAX_QUOTES]:
        if quote.strip() and fold_whitespace(quote) in folded:
            quotes.append(quote.strip())
        else:
            dropped += 1
    reasons = [reason.strip() for reason in judgment.reasons[:_MAX_REASONS] if reason.strip()]
    if dropped:
        reasons.append(f"({dropped} unverifiable quote(s) dropped)")
    hard_filter = judgment.hard_filter_failed.strip()
    quote = judgment.hard_filter_quote.strip()
    clause = ""
    score = judgment.score
    if hard_filter:
        overturned = _unsupported_hard_filter(
            hard_filter, quote, posting, criteria, judgment.hard_filter_pay
        )
        if overturned:
            reasons.append(overturned)
            hard_filter = ""
            # The judge zeroes `score` for a filtered posting; once the filter
            # is overturned, rank it on the wants alone (#544 review).
            if judgment.wants_score is not None:
                score = judgment.wants_score
            else:
                reasons.append("(no score without the filter was returned; shown as 0)")
        else:
            clause = hard_filter
            hard_filter = f'{hard_filter} (posting: "{fold_whitespace(quote)}")'
    return ScoredOpening(
        url=url,
        company=company,
        title=judgment.title.strip(),
        score=max(0, min(100, score)),
        hard_filter_failed=hard_filter,
        hard_filter_clause=clause,
        hard_filter_quote=fold_whitespace(quote) if clause else "",
        judged_by=f"{response.provider}/{response.model}",
        prompt_version=JUDGE_PROMPT_VERSION,
        reasons=reasons,
        quotes=quotes,
    )


# A hard filter removes a posting from every surface, so it has to rest on
# what the posting states (#544). These words mark a reading of the posting,
# not a statement in it.
_GUESS_WORDS = re.compile(
    r"\b(likely|unlikely|probably|presumably|expected to|suggests?|implies|may|could|"
    r"appears?|would (?:probably|likely)|is (?:probably|likely))\b",
    re.IGNORECASE,
)
_PAY_WORDS = re.compile(r"\b(salary|base|pay|comp|compensation|wage|ote)\b", re.IGNORECASE)
_FLOOR_WORDS = re.compile(
    r"\b(below|under|less than|lower than|beneath|minimum|floor|at least)\b", re.IGNORECASE
)
# Any written number, with an optional k/m: only used to check that a figure
# the judge reports appears in the words it quoted, never to read pay (#717).
_FIGURE = re.compile(r"(\d[\d,]*(?:\.\d+)?)\s?([kKmM])?\b")
# Words too common to show that a quote is about a clause.
_STOPWORDS = frozenset(
    "the and for with that this from are was were will you your our not any all only role "  # noqa: SIM905
    "roles job jobs must have has can per who which what when where into within than then "
    "also been being more most such very".split()
)


def _figures(text: str) -> list[tuple[float, bool]]:
    """Each written number with its k/m applied, and whether it is a bare
    number under 1,000 that may be an abbreviated range end ("190" of
    "$190-230k")."""
    values = []
    for number, scale in _FIGURE.findall(text):
        value = float(number.replace(",", ""))
        bare = not scale and value < 1_000
        values.append((value * {"k": 1e3, "m": 1e6}.get(scale.lower(), 1.0), bare))
    return values


def _figure_in(value: float, text: str) -> bool:
    """`value` is written in `text`: at its own value, or, only for a bare
    abbreviated end, borrowing a k/m scale (#723 review). A number written in
    full is never read as a thousand times itself."""
    return any(
        abs(written - value) < 0.5
        or (bare and any(abs(written * scale - value) < 0.5 for scale in (1e3, 1e6)))
        for written, bare in _figures(text)
    )


def _content_words(text: str) -> set[str]:
    """Terms that show what a sentence is about. Short words are dropped,
    except acronyms such as AI, US or UK (#723 review)."""
    words = re.findall(r"[A-Za-z0-9]+(?:-[A-Za-z0-9]+)*", text)
    return {
        word.lower()[:5]
        for word in words
        if (len(word) >= 3 or (len(word) == 2 and word.isupper()))
        and word.lower() not in _STOPWORDS
    }


def _clause_context(clause: str, criteria: str) -> str:
    """The clause plus every criteria line that contains it, so the quote can
    match the person's fuller wording ("Remote only (no hybrid)")."""
    folded = fold_whitespace(clause).lower()
    lines = [line for line in criteria.splitlines() if folded and folded in line.lower()]
    return " ".join([clause, *lines])


def _unsupported_hard_filter(
    clause: str, quote: str, posting: str, criteria: str, pay: _HardFilterPay | None = None
) -> str:
    """Why this hard-filter verdict cannot stand, or "" when it rests on the posting.

    Deterministic checks on the judge's verdict (#544, #717): it must quote
    the posting verbatim, must not be a guess, must quote words that bear on
    the clause, and a pay floor must not fire when the judge's own figures,
    found in its quote, put the posting's top at or above the floor in the
    same currency and period. An overturned verdict keeps the posting
    visible, with this reason attached, rather than removing it silently.
    """
    folded_posting = fold_whitespace(posting)
    kept = f"Hard filter not applied ({clause}): "
    if not quote or fold_whitespace(quote) not in folded_posting:
        return kept + "the judge quoted nothing the posting states. Check it yourself."
    guess = _GUESS_WORDS.search(clause)
    # A word the criteria or the quoted posting itself uses ("you are
    # expected to travel weekly") is a statement, not the judge's guess.
    stated = (criteria + " " + quote).lower()
    if guess and guess.group(0).lower() not in stated:
        return kept + "it rests on a guess about the posting, not on what it states."
    numeric_pay = bool(_PAY_WORDS.search(clause)) and bool(_figures(clause))
    if not numeric_pay:
        # A real quote that says nothing about the clause doesn't prove it
        # (#717): the words must share at least one term with the clause.
        if not _content_words(quote) & _content_words(_clause_context(clause, criteria)):
            return (
                kept + "the quoted words don't mention what the clause is about. Check it yourself."
            )
        return ""
    if not _figures(quote):
        return kept + "the quoted words contain no pay figure to filter on."
    if pay is None or pay.floor is None or not _FLOOR_WORDS.search(clause):
        return ""
    top = pay.posted_max if pay.posted_max is not None else pay.posted_min
    currency = (pay.currency or "").strip().upper()
    comparable = (
        top is not None
        and _figure_in(pay.floor, clause)
        and _figure_in(top, quote)
        # A currency or period either side leaves unstated is never assumed:
        # "$" alone can be USD or CAD, and an hourly floor is not an annual one.
        and bool(currency)
        and currency == (pay.floor_currency or "").strip().upper()
        and bool(pay.period)
        and (pay.period or "").strip().lower() == (pay.floor_period or "").strip().lower()
    )
    if comparable and top is not None and top >= pay.floor:
        return (
            kept + f"the posting publishes {currency} {top:,.0f}, at or above "
            f"{currency} {pay.floor:,.0f}. A wide band leaves the level open."
        )
    return ""


def rank_candidates(
    candidates: list[tuple[str, str]],
    positives: list[str],
    embedder: EmbeddingProvider,
) -> list[str]:
    """Order candidate (key, text) pairs by cosine to the positive centroid.

    The embedding recall layer, engaged only when candidates exceed the
    judge budget. Anchors are the user's own acts (titles of roles they
    assessed); with no anchors the original order stands — recall never
    invents a preference.
    """
    if not candidates:
        return []
    keys = [key for key, _ in candidates]
    if not positives:
        return keys
    from wingman.application.similarity import _dot, _mean, _normalize

    anchor_vectors = embedder.embed(positives, input_type="document")
    centroid = _mean([_normalize(vector) for vector in anchor_vectors])
    candidate_vectors = embedder.embed([text for _, text in candidates], input_type="document")
    scored = [
        (key, _dot(_normalize(vector), centroid))
        for key, vector in zip(keys, candidate_vectors, strict=True)
    ]
    scored.sort(key=lambda pair: pair[1], reverse=True)
    return [key for key, _ in scored]


def _ashby_posting_text(url: str, fetch: Callable[[str], bytes]) -> str | None:
    """Route an Ashby job URL through Ashby's public job-board API (#486).

    Returns the posting's plain-text description, or None on any mismatch
    or failure — never raises. This is a best-effort shortcut: the caller
    falls back to the ordinary plain-GET path (and its ordinary error) on
    None, so a wrong guess here costs nothing.
    """
    match = _ASHBY_JOB_URL_RE.match(url)
    if match is None:
        return None
    api_url = f"https://api.ashbyhq.com/posting-api/job-board/{match['org']}"
    try:
        board = json.loads(fetch(api_url))
        jobs = board["jobs"] if isinstance(board, dict) else []
        job = next((j for j in jobs if j.get("id") == match["job_id"]), None)
        text = str(job["descriptionPlain"]).strip() if job else ""
    except Exception:  # noqa: BLE001 — best-effort shortcut, caller falls back on any failure
        return None
    return text or None


def _posting_text(url: str, fetcher: Callable[[str], bytes] | None) -> str:
    """Fetch one posting to judgeable text — read-only, no inbox archive.

    Scoring is triage; 'wingman assess' remains the archival act that
    persists a SourceRecord. A page with no extractable text is skipped
    with a visible note, never judged on nothing.
    """
    from wingman.application.research import extract_page
    from wingman.infrastructure.fetch import FetchError, fetch_url

    url = url.strip()
    if not url.startswith("https://"):
        raise IngestError(f"only https:// postings are fetched (RFC-009); got {url!r}")
    fetch = fetcher if fetcher is not None else fetch_url

    ashby_text = _ashby_posting_text(url, fetch)
    if ashby_text is not None and len(ashby_text) >= _MIN_POSTING_CHARS:
        return ashby_text

    try:
        data = fetch(url)
    except FetchError as exc:
        raise IngestError(f"fetch failed: {exc}") from exc
    text, _links = extract_page(data, url)
    text = text.strip()
    if len(text) < _MIN_POSTING_CHARS:
        if _ASHBY_JOB_URL_RE.match(url) is not None:
            hint = (
                "this is an Ashby-hosted posting, and its public job-board API lookup "
                "also failed (org may not publish a public board, or the job was "
                "removed) — the page itself is JavaScript-rendered and not fetchable "
                "via plain GET"
            )
        else:
            hint = (
                "likely a login wall, or a JavaScript-rendered job board (Ashby, "
                "etc.) that never server-renders posting text to a plain GET"
            )
        raise IngestError(f"almost no readable text ({len(text)} chars) — {hint}")
    return text


def _positive_anchors(storage: Storage) -> list[str]:
    """Titles of roles the user actually assessed: their acts, not guesses.

    A role a hard filter stopped (#500) is a no, not an anchor.
    """
    return [
        opportunity.title
        for opportunity in storage.list_opportunities()
        if opportunity.filtered is None
    ]


def score_company_openings(
    company: str,
    links: list[str],
    config: Config,
    storage: Storage,
    provider: ModelProvider,
    fetcher: Callable[[str], bytes] | None = None,
    embedder: EmbeddingProvider | None = None,
    apply_budget: bool = True,
) -> OpeningScores:
    """Fetch, recall-rank when over budget, and judge one company's openings.

    Requires the criteria doc; callers keep the old unscored behavior when
    it is absent. Per-link failures become notes, never exceptions — this
    runs inside overnight, where every failure is reported and none is
    fatal.

    apply_budget defaults to True: MAX_FETCHED_PER_COMPANY/MAX_JUDGED_PER_COMPANY
    are read fresh from the module globals at call time (not bound as
    parameter defaults), so a caller can still monkeypatch either constant
    and see it take effect. Pass apply_budget=False to lift both caps
    entirely — the full-board sweep (#488, score_full_board) does this; it
    has its own, separately-named ceiling upstream rather than this
    function's overnight budget.
    """
    criteria = load_criteria(config)
    if criteria is None:
        raise IngestError(f"no {CRITERIA_FILENAME} in the workspace — nothing to judge against.")
    result = OpeningScores()
    handled: set[str] = set()  # links that got a real attempt this run, any outcome
    max_fetched = MAX_FETCHED_PER_COMPANY if apply_budget else None
    max_judged = MAX_JUDGED_PER_COMPANY if apply_budget else None
    if max_fetched is not None and len(links) > max_fetched:
        result.drops.extend(
            BudgetDrop(company=company, url=url, stage="fetch", budget=max_fetched)
            for url in links[max_fetched:]
        )
        result.notes.append(
            f"{len(links) - max_fetched} of {len(links)} job link(s) "
            f"not fetched (budget {max_fetched}/run) — carried forward to the next run"
        )
    fetch_candidates = links if max_fetched is None else links[:max_fetched]
    postings: list[tuple[str, str]] = []
    for url in fetch_candidates:
        try:
            postings.append((url, _posting_text(url, fetcher)))
        except IngestError as exc:
            handled.add(url)
            result.notes.append(f"not scored [link]({url}): {exc}")
    if max_judged is not None and len(postings) > max_judged:
        try:
            if embedder is None:
                from wingman.providers.router import get_embedding_provider

                embedder = get_embedding_provider(config)
            by_url = dict(postings)
            ranked = rank_candidates(postings, _positive_anchors(storage), embedder)
            postings = [(url, by_url[url]) for url in ranked]
        except (EmbeddingError, IngestError) as exc:
            result.notes.append(f"recall ranking unavailable ({exc}); judging in page order")
        result.notes.append(
            f"{len(postings) - max_judged} opening(s) beyond the judge budget "
            f"({max_judged}/run) left unscored — carried forward to the next run"
        )
        result.drops.extend(
            BudgetDrop(company=company, url=url, stage="judge", budget=max_judged)
            for url, _ in postings[max_judged:]
        )
        postings = postings[:max_judged]
    for url, text in postings:
        handled.add(url)
        try:
            opening = judge_posting(text, criteria, provider, url=url, company=company)
        except IngestError as exc:
            result.notes.append(f"judge failed [link]({url}): {exc}")
            continue
        (result.filtered if opening.filtered else result.scored).append(opening)
    result.scored.sort(key=lambda opening: opening.score, reverse=True)
    result.pending = [url for url in links if url not in handled]
    _logger.info(
        "scored company=%s judged=%d filtered=%d notes=%d pending=%d",
        company,
        len(result.scored),
        len(result.filtered),
        len(result.notes),
        len(result.pending),
    )
    return result


def score_full_board(
    name: str,
    config: Config,
    storage: Storage,
    provider: ModelProvider,
    fetcher: Callable[[str], bytes] | None = None,
    embedder: EmbeddingProvider | None = None,
) -> OpeningScores:
    """Score EVERY jobish link currently on a company's watched pages (#488).

    Overnight scoring only ever judges links NEW since the last research
    diff (research_company/_scored_opening_actions): a posting already on
    the page before scoring existed, or before the tenant started watching,
    is structurally invisible to it forever, however well it matches. This
    is the deliberate, user-triggered "score everything currently open"
    sweep instead.

    Reuses research_company's own fetch rather than adding a second one:
    research_company already does one GET per approved source and saves the
    page's FULL current link set to its ResearchSnapshot (extract_page's
    complete `links`, not just the diffed-new subset a ResearchReport
    surfaces) — this reads those just-refreshed snapshots for every link
    currently on the page, instead of re-fetching the source pages itself.
    Each individual job posting is still fetched once here, same as
    overnight, via score_company_openings.

    Bypasses the overnight per-run budgets (MAX_FETCHED_PER_COMPANY,
    MAX_JUDGED_PER_COMPANY) entirely — see score_company_openings — but is
    bounded by the separately-named SWEEP_LINK_CAP, reported visibly if it
    fires (RFC-031 discipline: nothing here is silently dropped).
    """
    from wingman.application.research import research_company
    from wingman.application.similarity import company_key

    key = company_key(name)
    if not key:
        raise IngestError("company name is empty — nothing to score.")
    research_company(name, config, storage, fetcher)
    links: list[str] = []
    seen: set[str] = set()
    for source in storage.list_company_sources(key):
        if source.paused:
            continue
        snapshot = storage.get_research_snapshot(key, source.url)
        if snapshot is None:
            continue
        for link in snapshot.links:
            if link in seen:
                continue
            if any(word in link.lower() for word in JOBISH_KEYWORDS):
                seen.add(link)
                links.append(link)
    capped_note: str | None = None
    if len(links) > SWEEP_LINK_CAP:
        capped_note = (
            f"{len(links) - SWEEP_LINK_CAP} of {len(links)} jobish link(s) on the board "
            f"not swept (sweep cap {SWEEP_LINK_CAP}/invocation)"
        )
        links = links[:SWEEP_LINK_CAP]
    result = score_company_openings(
        name,
        links,
        config,
        storage,
        provider,
        fetcher=fetcher,
        embedder=embedder,
        apply_budget=False,
    )
    if capped_note:
        result.notes.insert(0, capped_note)
    _logger.info("full board sweep company=%s links=%d", name, len(links))
    return result


def render_opening_scores(company: str, outcome: OpeningScores) -> str:
    """Plain-text report for the CLI/MCP surfaces: scored, filtered, notes —
    RFC-031's visible-suppression discipline (nothing here vanishes quietly)."""
    lines = [
        (
            f"Score board: {company} — {len(outcome.scored)} scored, "
            f"{len(outcome.filtered)} filtered, {len(outcome.notes)} note(s)"
        )
    ]
    for opening in outcome.scored:
        title = opening.title or "opening"
        lines.append(f"\n{opening.score}/100 — {title}")
        lines.append(f"  {opening.url}")
        lines.extend(f"  - {reason}" for reason in opening.reasons)
        lines.extend(f'  quote: "{quote}"' for quote in opening.quotes)
    if outcome.filtered:
        lines.append("\nFiltered by criteria:")
        for opening in outcome.filtered:
            lines.append(f"  - ({opening.hard_filter_failed}) {opening.url}")
    if outcome.notes:
        lines.append("\nNotes:")
        lines.extend(f"  - {note}" for note in outcome.notes)
    return "\n".join(lines)
