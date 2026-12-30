"""How to set this up, answered from inside the conversation (issue #360).

Somebody handed two links has no idea what to do next. The answer exists —
`docs/WALKTHROUGH-HOSTED.md` is written for exactly this person — but it is
a file in a repository they do not have, and that document's whole premise
is that they never touch a terminal. So the instructions live everywhere
except where they are standing.

This collects nothing and changes nothing. It reads the workspace and
returns guidance, the same shape `perspectives_start` uses one step later
in the journey.

Two things keep it from being a recital of the walkthrough:

- It reports what is TRUE HERE. "Add your CV" is noise to somebody with
  seven roles already ingested, and a step somebody has plainly finished
  reads as a machine not paying attention. For an established workspace
  the unfinished work comes from `completeness.next_actions`, so this
  never grows a second, drifting opinion about what matters next. A
  workspace with no finished steps is the one exception: it gets the
  first-run promise, opener and doors (onboarding slice 1), and the
  completeness checklist waits until their goal and time are known — a
  criteria-first list before listening contradicts the opener. An
  operator action or question still renders in that branch, because
  `setup_guide` acknowledges delivery after rendering and deferring the
  checklist must not burn a once-only message unread.
- It knows which deployment it is in. A tenant on the shared process has
  an overnight run happening for them already; telling them to schedule
  one is the single most common wrong answer, and it wastes their time on
  something that is somebody else's job.
"""

from __future__ import annotations

from wingman.application.completeness import CompletenessReport, next_actions
from wingman.infrastructure.config import Config
from wingman.infrastructure.tenants import is_tenant_config


def _overnight_lines(config: Config) -> list[str]:
    """What is already running, versus what they must arrange themselves."""
    if is_tenant_config(config):
        return [
            (
                "**The overnight run already happens for you.** Somebody else operates "
                "this instance; a refresh runs on their schedule and writes you a dated "
                "digest. There is nothing for you to install, schedule, or keep alive."
            ),
            "  Ask for it with: show me today's digest, then help me triage it",
        ]
    return [
        (
            "**The overnight run is yours to schedule.** `wingman overnight` "
            "deep-refreshes everything you follow and writes a dated digest. Nothing "
            "runs it for you — wingman has no daemon, deliberately."
        ),
        "  Schedule it with cron or launchd (docs/INSTALL.md), then: show me today's digest",
    ]


# The trust-forward promise, verbatim with wingman_flow's first-run script
# and the onboarding spec (slice 1). Duplicated as text rather than imported
# because the two surfaces render independently; change all three together.
_FIRST_RUN_PROMISE = (
    "Job searching asks a lot of you, so Wingman carries the context and "
    "the friction. Start with whatever you have — a resume, LinkedIn, a "
    "role you're eyeing, or just an urge to change where you are. "
    "We'll suggest the next step, respect your time and the emotional "
    "burden, and show our evidence: your words stay yours, inference is "
    "labeled and correctable, and gaps stay gaps until we develop them "
    "together. Every session ends with what you've earned and where "
    "you'll resume."
)


def _tail_lines(config: Config) -> list[str]:
    """Overnight, where to look, and the standing rhythm — same for first
    run and established workspaces, in the established order."""
    lines = _overnight_lines(config)
    lines.extend(
        [
            "",
            "**Where to look**",
            "  Your page — uploads at the top, everything written for you underneath.",
            "  Profile — every claim with the evidence behind it, contested ones first.",
            "  Progress — how far through each section you are, and what is missing.",
            "",
            "**When you are lost**, say: what's my status",
            "  It leads with what to do next rather than a wall of counts.",
            "",
            "**What changed lately**, say: what's new in wingman",
            "",
            (
                "**A standing rhythm** — a daily or weekly briefing in your own client "
                "— is worth setting up once the above is in place. Ask for it and "
                "wingman will walk you through the choices and hand you the prompt."
            ),
        ]
    )
    return lines


def _render_first_run(config: Config, report: CompletenessReport) -> str:
    """No finished steps yet: promise, opener and doors first.

    The completeness checklist is deferred until goal and time are known.
    Operator entries are the exception — delivery is acknowledged after
    this renders, so a once-only operator message shown nowhere would be
    burned unread (issue #224).
    """
    lines = [
        "Getting set up with wingman",
        "",
        _FIRST_RUN_PROMISE,
        "",
        (
            "**Start with three questions**, one at a time: What do you want "
            "to achieve here today? What brought you here today? (only if "
            "that is not already answered) How much time do you have — and "
            "who drives, you or Wingman?"
        ),
        "",
    ]

    operator = [a for a in next_actions(report) if a.from_the_operator]
    if operator:
        lines.extend(["**From whoever runs this machine**", ""])
        for action in operator:
            lines.append(f"- {action.title} — {action.why}")
            lines.append(f"  → {action.how}")
            if action.attribution:
                lines.append(f"  _{action.attribution}_")
        lines.append("")

    lines.extend(
        [
            (
                "**Ways in** — pick by your goal and the time you have; no "
                "door is a prerequisite for another:"
            ),
            (
                "- **Your resume, in whatever form you have it** — upload it "
                "on your page or paste it here. A few minutes to add."
            ),
            (
                "- **LinkedIn, even if you are unhappy with it** — the PDF "
                "export or data export is evidence either way; what is "
                "missing or stale is information, not a failure."
            ),
            (
                "- **A guided interview** — say: help me build my profile. "
                "Naming people you would be glad or horrified to be "
                "associated with (Values) takes 12-15 minutes with the "
                "readout; reacting to things you have read takes about 10; "
                "naming organisations about 8."
            ),
            "",
            (
                "An urge to change where you are — a need to make "
                "progress — with direction but no "
                "target job description? **Values first is the "
                "recommendation** — who you want to work with and what you "
                "value, before criteria there is no target to score "
                "against yet. The choice stays yours: resume or LinkedIn "
                "evidence first is equally legitimate."
            ),
            "",
            (
                "Only five minutes? Start Values and pause at the time "
                "boundary. Wingman owns the clock, stops at a natural "
                "break, and ends with an earned readout naming the pending "
                "step. Full Values with readout is 12-15 minutes; it is "
                "never sold as five."
            ),
            "",
            (
                "Every finished or paused loop ends with that earned "
                "readout, brief: what you built, what it unlocks, the next "
                "step with its rough time cost, and permission to stop and "
                "resume at the named pending step. No points, no "
                "gamification; gaps stay gaps."
            ),
            "",
            (
                "The fuller checklist of what this workspace still needs "
                "waits until your goal and time are known — say: what's my "
                "status, any time, and it leads with what to do next."
            ),
            "",
        ]
    )
    lines.extend(_tail_lines(config))
    return "\n".join(lines)


def render_setup_guide(config: Config, report: CompletenessReport) -> str:
    """First-run guidance, shaped by what this workspace already has."""
    done = _finished_steps(report)
    if not done:
        return _render_first_run(config, report)
    # The heading follows the workspace. "Getting set up" is right for an
    # empty one and wrong for an established one — and nobody with a
    # populated workspace asks how to set up, so a first-run title is how
    # this tool stops being called by the people it still has answers for
    # (#365). The content already adapted; the label did not.
    lines = [
        "Where you are with wingman",
        "",
        (
            "Wingman helps you find a small number of genuinely good roles and be the "
            "obvious candidate for them — rather than helping you apply to more things. "
            "Everything it tells you traces back to something you or somebody else "
            "actually wrote, and it never sends anything on your behalf."
        ),
        "",
    ]

    todo = next_actions(report)
    if todo:
        lines.extend(["**What to do next**, hardest-working first:", ""])
        for number, action in enumerate(todo, start=1):
            lines.append(f"{number}. {action.title} — {action.why}")
            lines.append(f"   → {action.how}")
            # Somebody new to the box is exactly the person who cannot tell
            # an operator's instruction from a measured gap, so the
            # provenance line is not optional here either (issue #224).
            if action.attribution:
                lines.append(f"   _{action.attribution}_")
        lines.append("")
    else:
        lines.extend(["**Nothing outstanding** — every section has something in it. ", ""])

    finished = ", ".join(done)
    lines.extend([f"Already done here, so skip anything that says otherwise: {finished}.", ""])
    if report.job_criteria.exists:
        # Done is not done forever. Criteria age — the digest already raises
        # a criteria-review action once the document is a month old — and
        # presenting them as permanently settled compounds, because every
        # opening scored afterwards is judged against a document nobody
        # revisited (#365).
        lines.extend(
            [
                (
                    "Your job criteria can be revisited whenever they stop fitting — "
                    "say: review my job criteria. They age, and every opening is scored "
                    "against them until you do."
                ),
                "",
            ]
        )

    lines.extend(_tail_lines(config))
    return "\n".join(lines)


def _finished_steps(report: CompletenessReport) -> list[str]:
    """Steps this workspace has plainly completed.

    Named so the guidance can say "skip that": a person who uploaded a CV an
    hour ago and is then told to upload a CV stops trusting the rest of it.
    """
    done: list[str] = []
    if report.career.roles:
        done.append(f"{report.career.roles} roles from your own documents")
    if report.job_criteria.exists:
        done.append("job criteria set, so openings are scored")
    if report.values.profile_built:
        done.append("a values profile built")
    # Interview answers count before any profile is built from them: somebody
    # who just did the Values-first path is not a first run (#705).
    captures = sum(entry.count for entry in report.interview)
    if captures:
        done.append(f"{captures} interview answer{'s' if captures != 1 else ''} captured")
    if report.people or report.unfollowed_people:
        done.append(f"{len(report.people) + report.unfollowed_people} people tracked")
    return done


__all__ = ["render_setup_guide"]
