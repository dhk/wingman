# Completion design: where you are, what's next, what you can do with this

Dave, Dec 31, 2026. Origin: the Dec 30 whanau-45 session with Runa and the
low-motivation persona it surfaced — "Just keep me going. Just tell me the
next thing I have to do." People will not work through a process without
reinforcement, so Wingman owes them a sense of completion. Three models:

1. **"How complete are you?"** — where am I in the process?
2. **"What can you do next?"** — the motivational surface; one next thing.
3. **"What can you do with this?"** — given what exists now, what just
   became possible?

## Ontology

A simple ontology people can navigate instinctively, three dimensions:

- **Who you are** — values, evidence, self-description
- **How you present** — résumé, publishing, briefing doc, LinkedIn
- **Progress and activities** — networking, contacting old friends,
  reviewing jobs, weekly commitments

## Completion is per initiative

Tasks and initiatives within each dimension have their own sense of
completion: a résumé for one role might be complete, whereas a résumé and
evidence for another role might not. Dimensions are where initiatives sit —
the ontology you navigate by — not things that themselves fill up. There
is no dimension percentage and no overall score.

Gaps are named. Counts appear only where a real denominator exists (the
values floor, the interview per-subtype cap — contracts the code already
enforces; AGENTS.md invariant 9). We're not doing physics here: it is a
guideline to help people understand whether they're in the process.

## Initiatives: declared, proposed, seeded

Both routes create initiatives: the person declares one ("I'm going for
this role"), or the system proposes one from state ("your evidence
supports a briefing doc — start one?"). Acceptance gates tracking, so the
board never fills with initiatives nobody chose.

Slice 1 adds a third, read-only origin: **seeded** — initiatives derived
from what already exists in the workspace, computed from the completeness
report with no new data collection and no stored state.

## No blank slate

The Figma design principle: a person always knows what they can do next,
or is prompted. "What can you do next?" is a standing guarantee, not a
button. When nothing is outstanding, the readout still prompts with doors
to choose from — never an empty page, and never a default shortlist
(Dec 23 onboarding decision).

## Build shape

Built in the core, rendered for the person. No MCP-vs-hosted
differentiation as a design target: one state model
(`application/initiatives.py`, pure derivation from `CompletenessReport`),
rendered in the completeness report's Markdown and HTML twins as a
"Where you are" section. Additive only — existing sections, ordering,
tool signatures, and next-actions ranking (including operator-action
precedence and attribution) are unchanged.

## Slice plan

1. **Completeness readout over existing state** (this slice): seeded
   initiatives (values, evidence, self-description / résumé / job
   criteria, people, opportunities), named gaps, counts where a
   denominator exists, next action always shown.
2. **Proposals and unlocks** — "What can you do with this?": system-
   proposed initiatives from state thresholds, acceptance gating
   tracking, person-declared initiatives (e.g. a résumé for a named
   role, with its own gaps).
3. **Weekly commit-three** — the unmotivated-user mode: commit to three
   things for the week, Wingman tracks just those, goal-conditioned
   top-three next actions.

Each slice additive; how slice 1 lands and how people encounter it
decides the shape of slices 2–3.
