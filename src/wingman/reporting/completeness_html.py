"""Completeness, rendered pretty: a styled HTML twin of completeness.md.

Same pattern as `digest_html.py`: built from the run's structured
`CompletenessReport` directly, not by parsing the Markdown back. Reuses the
shared design tokens (`export.WINGMAN_PDF_CSS`) so this looks like every
other Wingman artifact — no separate palette. Self-contained (inline CSS),
opens anywhere, attaches cleanly (RFC-009: nothing fetched at render time).
"""

from __future__ import annotations

import html

from wingman.application.completeness import CompletenessReport, PersonCompleteness
from wingman.reporting.completeness import (
    BLOCKED_SECTIONS,
    MAX_PEOPLE_LISTED,
    NO_FOLLOWED_PEOPLE,
    companies_listed,
    people_heading,
    unfollowed_people_line,
)
from wingman.reporting.export import WINGMAN_PDF_CSS

_COMPLETENESS_CSS = """
.completeness { max-width: 760px; margin: 0 auto; padding: 48px 24px 64px; }
.todo { padding-left: 20px; }
.todo li { margin-bottom: 14px; line-height: 1.5; }
.todo code { font-size: 12px; }
.meter-row { display: flex; align-items: center; gap: 12px; padding: 6px 0; }
.meter-label { flex: 0 0 200px; font-size: 14px; }
.meter-track { flex: 1; height: 8px; border-radius: 4px; background: var(--bg3);
  overflow: hidden; }
.meter-fill { height: 100%; background: var(--accent); border-radius: 4px; }
.meter-value { flex: 0 0 auto; font-size: 12px; color: var(--text-dim);
  font-family: var(--font-mono); min-width: 3ch; text-align: right; }
.sub-list { margin: 8px 0 20px; padding-left: 0; list-style: none; }
.sub-list li { padding: 4px 0; border-top: 1px solid var(--border-light);
  font-size: 13px; color: var(--text-muted); }
.sub-list li:first-child { border-top: none; }
.sub-list b { color: var(--text); font-weight: 600; }
.blocked { border-left: 3px solid var(--accent-orange); padding: 8px 0 8px 16px;
  margin: 8px 0; color: var(--text-muted); font-size: 13px; }
"""


def _e(text: str) -> str:
    return html.escape(text, quote=True)


def _meter(label: str, value: int, target: int | None = None) -> str:
    """One meter row. Without a known target, the bar reads full when
    value > 0 and empty at 0 — there is no fake percentage to compute
    against an invented denominator (AGENTS.md invariant 9)."""
    if target:
        pct = min(100, round(100 * value / target))
        shown = f"{value}/{target}"
    else:
        pct = 100 if value else 0
        shown = str(value)
    return (
        '<div class="meter-row">'
        f'<span class="meter-label">{_e(label)}</span>'
        f'<div class="meter-track"><div class="meter-fill" style="width:{pct}%"></div></div>'
        f'<span class="meter-value">{_e(shown)}</span>'
        "</div>"
    )


def _person_line(person: PersonCompleteness) -> str:
    where = f" ({_e(person.company)})" if person.company else ""
    link = "linked" if person.linked else "no LinkedIn/feed"
    logged = f"{person.log_entries} log entr{'y' if person.log_entries == 1 else 'ies'}"
    return f"<li><b>{_e(person.name)}</b>{where} — {link}, {logged}</li>"


# What the badge in front of an operator-side line says. A page is scanned
# rather than read top to bottom, so this goes BEFORE the text; the fuller
# attribution goes after it (issue #224).
_OPERATOR_BADGES = {
    "operator": "from the operator of this machine",
    "operator_question": "a question from the operator of this machine",
}


def _todo_html(report: CompletenessReport) -> list[str]:
    """The 'what do I do next' half, first on the page.

    Somebody opening this wants to know what to do, not to derive it from
    six sections of counts. Every line names the consequence of the gap and
    the sentence that closes it.
    """
    from wingman.application.completeness import next_actions

    actions = next_actions(report)
    parts = ['<div class="section-divider"><span>Things to do</span></div>']
    if not actions:
        parts.append('<p class="dim">Nothing outstanding — every section has something in it.</p>')
        return parts
    parts.append('<ol class="todo">')
    for action in actions:
        # An operator action is somebody's instruction, and an operator
        # question is somebody's question — neither is a measurement of this
        # workspace (issue #224). Both are labelled before they are read and
        # attributed after, never styled as one more count. The test is
        # `from_the_operator` rather than `origin == "operator"` so a third
        # origin cannot arrive unlabelled.
        badge = (
            f'<span class="dim">[{_OPERATOR_BADGES[action.origin]}] </span>'
            if action.from_the_operator
            else ""
        )
        attribution = (
            f'<br><span class="dim">{_e(action.attribution)}</span>' if action.attribution else ""
        )
        parts.append(
            f"<li>{badge}<b>{_e(action.title)}</b><br>"
            f'<span class="dim">{_e(action.why)}</span><br>'
            f"<code>{_e(action.how)}</code>{attribution}</li>"
        )
    parts.append("</ol>")
    return parts


def _where_you_are_html(report: CompletenessReport) -> list[str]:
    """The initiative readout (docs/COMPLETION-DESIGN.md), HTML twin of the
    Markdown section: three dimensions, per-initiative gaps, and a next
    action that is always present — no blank slate."""
    from wingman.application.initiatives import initiative_readout

    readout = initiative_readout(report)
    parts = ['<div class="section-divider"><span>Where you are</span></div>']
    for dimension in readout.dimensions:
        parts.append(f"<h3>{_e(dimension.title)}</h3>")
        parts.append('<ul class="sub-list">')
        for initiative in dimension.initiatives:
            state = "complete" if initiative.complete else "in progress"
            details = [f"has: {item}" for item in initiative.present]
            details += [f"missing: {gap.label}" for gap in initiative.gaps]
            suffix = (
                f' — <span class="dim">{"; ".join(_e(d) for d in details)}</span>'
                if details
                else ""
            )
            parts.append(f"<li><b>{_e(initiative.title)}</b> ({state}){suffix}</li>")
        parts.append("</ul>")
    action = readout.next_action
    badge = (
        f'<span class="dim">[{_OPERATOR_BADGES[action.origin]}] </span>'
        if action.from_the_operator
        else ""
    )
    attribution = (
        f'<br><span class="dim">{_e(action.attribution)}</span>' if action.attribution else ""
    )
    parts.append(
        f"<p>{badge}<b>Next: {_e(action.title)}</b><br>"
        f'<span class="dim">{_e(action.why)}</span><br>'
        f"<code>{_e(action.how)}</code>{attribution}</p>"
    )
    return parts


def render_completeness_html(report: CompletenessReport) -> str:
    career = report.career
    body: list[str] = [
        f"<h1>Completeness — {report.generated_at.date().isoformat()}</h1>",
        '<div class="meta">local data only — no fetch, no model call</div>',
        *_todo_html(report),
        *_where_you_are_html(report),
        '<div class="section-divider"><span>Career Profile</span></div>',
        _meter("Roles", career.roles),
        _meter("Achievements", career.achievements),
        _meter("Skills", career.skills),
        _meter("Testimonials", career.testimonials),
        '<div class="section-divider"><span>Job Criteria</span></div>',
    ]
    if report.job_criteria.exists:
        body.append('<p class="dim">job-criteria.md exists — openings are scored against it.</p>')
    else:
        body.append(
            '<p class="dim">job-criteria.md does not exist yet — openings are scored '
            "unweighted. Call job_criteria(action='review') to start the seeding "
            "interview.</p>"
        )
    body.append(f'<div class="section-divider"><span>{people_heading(report)}</span></div>')
    if report.people:
        ordered = sorted(report.people, key=lambda p: (p.log_entries, p.linked))
        body.append('<ul class="sub-list">')
        body.extend(_person_line(person) for person in ordered[:MAX_PEOPLE_LISTED])
        if len(ordered) > MAX_PEOPLE_LISTED:
            body.append(f"<li>…and {len(ordered) - MAX_PEOPLE_LISTED} more</li>")
        body.append("</ul>")
    else:
        body.append(f'<p class="dim">{_e(NO_FOLLOWED_PEOPLE)}</p>')
    if report.unfollowed_people:
        body.append(f'<p class="dim">{_e(unfollowed_people_line(report.unfollowed_people))}</p>')
    body.append(
        f'<div class="section-divider"><span>Companies '
        f"({len(report.companies)} attributable)</span></div>"
    )
    if report.companies:
        shown, more = companies_listed(report)
        for company in shown:
            body.append(f"<h3>{_e(company.name)}</h3>")
            body.append(_meter("People followed", company.people_watched))
            body.append(_meter("Documents", company.documents))
            body.append(
                _meter(
                    "POV cards",
                    company.pov_cards,
                    target=company.people_watched or None,
                )
            )
        if more:
            body.append(f'<p class="dim">…and {more} more</p>')
    else:
        body.append(
            '<p class="dim">None yet — follow a company with company_follow or watchlist add.</p>'
        )
    # The interview is the one section with a denominator the code actually
    # enforces — application.interview's per-subtype cap — so these meters
    # show real progress rather than the full-or-empty bar every count
    # without a target has to settle for (AGENTS.md invariant 9).
    body.append('<div class="section-divider"><span>Interview</span></div>')
    current = ""
    for row in report.interview:
        if row.category != current:
            current = row.category
            body.append(f"<h3>{_e(current)}</h3>")
        body.append(_meter(row.subtype, row.count, target=row.cap))
    assessed = report.opportunities.assessed
    body.append('<div class="section-divider"><span>Applications</span></div>')
    body.append(
        f'<p class="dim">{assessed} opportunit{"y" if assessed == 1 else "ies"} assessed '
        "— opportunities_list names them.</p>"
    )
    if BLOCKED_SECTIONS:
        body.append('<div class="section-divider"><span>Blocked</span></div>')
        for name, reason in BLOCKED_SECTIONS:
            body.append(f'<div class="blocked">⛔ <b>{_e(name)}</b> — {_e(reason)}</div>')
    joined = "\n".join(body)
    return (
        "<!doctype html>\n"
        '<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        f"<title>Completeness — {report.generated_at.date().isoformat()}</title>\n"
        f"<style>\n{WINGMAN_PDF_CSS}\n{_COMPLETENESS_CSS}</style>\n"
        f'<div class="completeness">\n{joined}\n</div>\n'
    )
