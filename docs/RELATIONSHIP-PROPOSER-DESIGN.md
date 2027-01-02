# The relationship proposer, including what calls suggest (#117)

Status: **Proposed. Draft for the owner's review.** Nothing here is built.
It revisits RFC-055, which deferred the proposer until there was evidence
the tickler was too thin. When accepted, the decision goes into
`docs/RFC.md` as one entry that amends RFC-055.

## Why revisit now

RFC-055 kept the proposer parked because nothing showed that the tickler
(RFC-037) under-served the user. The reason has changed, though not in the
way RFC-055 expected. Wingman now receives a kind of material the tickler
cannot read at all: **call transcripts** (`ingest_transcript`, transcript
sources under RFC-094, and per-quote profile claims in #394 / PR 753). A
call is where next steps, promises and changed plans are actually said.
Today the tickler can only say "you had a call"; whatever was agreed on it
stays in the file unless the user types it into the log by hand.

The owner's 2026-12-31 answer on #117 asks for the proposer to be designed
separately and, as part of it, for anything a call transcript suggests to be
folded in. This design does both, and keeps everything RFC-055 settled: no
confidence scores, no "expected outcome", and the user decides every change.

## What the proposer does

For one subject (a person, or a company under RFC-089), when something new
arrives, it proposes changes to that subject's relationship record. Each
proposal is one of four kinds:

| Kind | Example | Becomes, if accepted |
|---|---|---|
| Next move | "Send Jane the pricing deck." | The objective's `next_move` (RFC-037) |
| Log entry | "Call with Jane: agreed to revisit in March." | A relationship-log entry, `endorsed` tier (RFC-073) |
| Commitment | "You said you'd introduce her to Sam." | A log entry tagged waiting on me or on them (#435) |
| Objective revision | A new thesis, when the call contradicts the saved one | An updated objective, through the existing review step |

Every proposal cites at least one verbatim quote from its source: a
transcript turn, a log note, a post. Quotes are checked deterministically,
as everywhere else (RFC-026). A proposal with no quote that checks out is
dropped before the user sees it.

## What a call transcript contributes

This is the new part, and it reuses the rules #394 settled:

- **Whose words.** Only the Transcript tab is read, never Gemini's notes.
  The user says which speaker label is them, because labels are generated
  and can be wrong. The other party's turns can be quoted too, but only to
  support a commitment *they* made, a "waiting on them".
- **Direction from the speaker, not the model.** "I'll send it Friday"
  said by the user becomes a commitment waiting on the user; the same words
  from the other party become one waiting on them. The speaker label sets
  it, so the model cannot get the direction wrong.
- **Damaged quotes are flagged**, with the same check as #394 (repeated
  phrases, filler words), and every quote is shown exactly as transcribed.
- **Nothing about the other person's state of mind.** A proposal can say
  what was said and agreed; it never says how the other person feels
  (#116's "measure, never infer").

The transcript's profile claims (#394) and its relationship proposals are
separate outputs of the same filing: claims go to the career profile,
proposals to the relationship record. Both wait for confirmation.

## When it runs

- **When a transcript is filed** against a tracked person. This is the main
  trigger, and it is what the tickler cannot do.
- **When the tickler fires** (fresh material, or a stale next move), the
  digest's relationship action can offer "suggest a next move" instead of
  only repeating the saved one.
- **On request,** for one subject.

There is no nightly sweep over every objective, so cost follows real
events. Each run is one `synthesize_balanced` call over a bounded input:
the objective, the last few log entries, open commitments and the new
material. It counts against the user's spend like any other call.

## How the user sees and decides

Proposals wait in a pending list, the pattern #394 uses for transcript
claims. Each has an id and is accepted, edited or rejected on its own; the
digest shows one triageable line per subject with proposals waiting
(RFC-031), so mute and snooze work as they do now. Accepting changes the
record (RFC-099: a decision, so it needs the user's yes); rejecting leaves
it as it was. Unanswered proposals expire after 30 days rather than
piling up.

## What stays out

- **Confidence scores and expected outcomes** (RFC-055's leaning, kept).
- **Sending anything.** A proposed next move is text for the user to act
  on; Wingman never sends a message (RFC-006).
- **Mail and calendar content.** Those wait for #116's consent design. The
  proposer reads only material already in the workspace with consent.
- **Model-found commitments from the plain log.** #435 shipped owner tags
  first; finding commitments in the user's own log notes is a later step
  that can reuse this machinery once transcripts prove it.

## Build order

1. Transcript proposals only: on filing, propose commitments and a log
   entry from the call. Smallest useful slice, and it serves the case that
   motivated the revisit.
2. Next-move proposals from the tickler's trigger.
3. Objective revisions, only if 1 and 2 show they are needed.

## Questions for the owner

1. Should commitments the other party made ("waiting on them") be proposed
   at all, or only the user's own?
2. Is 30 days the right expiry for an unanswered proposal?
3. Start with step 1 alone?
