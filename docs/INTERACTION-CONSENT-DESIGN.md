# Interaction data: consent, sources and momentum (#116)

Status: **Proposed. Draft for the owner's review.** Nothing here is built.
When accepted, the decision goes into `docs/RFC.md` as one entry and this
file stays as the design record.

## The question

A momentum signal ("this relationship is warming", "you've gone quiet")
needs a record of interactions. Wingman deliberately holds very little of
that record, so a momentum number computed today would be confident fiction
(#116, RFC-037). This design decides three things together, because they are
one decision:

1. what the user agrees to when interaction data about **other people**
   comes into the workspace, from any source;
2. how that agreement is recorded, shown and withdrawn;
3. which momentum measures are worth computing, given what can be consented.

## What already exists

The "interim floor" #116 anticipated is live and has grown:

| Source | What it holds about the other person | How consent works today |
|---|---|---|
| Relationship log (RFC-037, RFC-073) | A dated note in the user's words, or an endorsed summary | By construction: the user wrote or approved it |
| Who owes the next step (#435, PR 752) | A tag on a log entry: waiting on me or on them | By construction |
| Filed call transcripts (RFC-094, `ingest_transcript`) | A dated call note against a named person; the original file kept | Preview, then the user names the person; nothing filed without the reviewed hash |
| LinkedIn `Connections.csv` (`people import-connections`) | Name, company, role, profile URL, connected-on date, and email where the export has it | The act of importing; the README says private identifiers are included |
| Transcript sources (Wispr Flow, RFC-094) | Titles, dates and participants of recordings; a transcript only once released | Connecting, then releasing each recording |

Two gaps follow from that table. None of these sources records what the
user agreed to in a form Wingman can show back. And the connections import
already brings in contact details about other people with no consent step
beyond running the command.

## Principles

1. **Consent is per source and per kind of data, and it is written down.**
   "Metadata" (when, which channel, which direction) and "content" (what
   was said) are separate grants. A source never gets more than it was
   granted.
2. **Only people already in the workspace.** Imported interactions attach to
   a person the user already tracks. A mailbox or calendar never creates
   people, and an interaction with nobody tracked is counted nowhere and
   stored nowhere.
3. **Measure, never infer about them.** Wingman may say "your last three
   messages to Jane had no reply"; it never says "Jane is losing interest".
   No metric describes the other person's state of mind.
4. **One sentence each, or not at all.** Every metric is explained in one
   sentence that names its inputs, and shows which sources fed it. A metric
   whose inputs are mostly missing says so instead of showing a number.
5. **Withdrawal is real.** Revoking a grant stops collection at once.
   Deleting what a grant brought in is a separate, explicit act that
   removes the imported rows and everything computed from them.
6. **Hosted users are told who else can read it.** On a shared server the
   operator can read workspace files (SECURITY.md). The grant screen says so
   before the first grant, not after.

## The consent record

A new `consent_grants` table, one row per grant:

| Field | Meaning |
|---|---|
| `source` | `linkedin_export`, `transcripts`, `gmail`, `calendar`, ... |
| `scope` | `metadata` or `content` |
| `granted_at`, `revoked_at` | When; a revoked row is kept as history |
| `granted_by` | The user's own words when they granted it, quoted |
| `notes` | What the grant screen said at the time, so the record shows what was agreed |

One tool, `consent` (CLI `wingman consent list|grant|revoke|delete-data`),
shows and changes grants. It follows RFC-099: granting is a decision, so it
is previewed and needs the user's yes; it is never inferred from a request
like "look at my calendar".

Existing sources get a grant row on upgrade that describes what they
already do: the relationship log and owes tags need none, filed transcripts
get `transcripts:content` dated to the first filing, and the connections
import gets `linkedin_export:metadata` dated to its first run. The migration
lists these back to the user once (as PR 751 does for name collisions), so
nothing was granted silently.

## Phase 8 connectors (Gmail, Calendar)

Read-only, and metadata by default:

- **Calendar metadata:** for each event with a tracked person among the
  attendees, store the date, the person and whether the user organised it.
  No title, no description, no other attendees.
- **Mail metadata:** for each message to or from a tracked person, store the
  date, the person and the direction. No subject, no body, no other
  recipients.
- **Content** is a separate grant and works like transcript sources: a
  sweep lists candidates by date and person, and nothing is read until the
  user releases that one item.

Each stored interaction carries its `source` and grant id, so a metric can
say which sources it saw, and `delete-data` can remove exactly what a grant
brought in.

## Momentum: what to compute

| Measure | One sentence | Needs | Phase |
|---|---|---|---|
| Last contact | "You last had contact with Jane 23 days ago (call, filed transcript)." | Any dated interaction | A |
| Who moved last | "The last step was yours; Jane hasn't replied since 12 Dec." | Direction, from owes tags, mail or calendar | A (tags), C (mail) |
| Initiation balance | "Of your last 6 contacts with Jane, you started 5." | Direction on every contact | C |
| Cadence change | "4 contacts in the last 90 days against 9 in the 90 before." | Reasonably complete coverage | C |
| Reply time | Not computed | Content timing per thread, and it describes them | Never |

Phase A uses only data that is already consented, so it can be built now
and tested against real use before any connector exists. Every measure
shows its coverage. A count built only from the manual log says "from what
you've logged", because user-logged counts must not imply complete inbox
coverage (#421).

## Phases

- **A. No new data.** Last contact and who-moved-last, from the log, owes
  tags and filed transcripts. Shown on the person view and in the digest's
  relationship lines. This answers #116's "is manual-only enough?" with
  evidence instead of a guess.
- **B. The consent record.** `consent_grants`, the `consent` tool, the
  upgrade grants and their one-time report. LinkedIn `Invitations.csv`
  (who reached out first) can land here under `linkedin_export:metadata`,
  which settles #421's direction field.
- **C. Connectors.** Calendar metadata first (least sensitive, most
  regular), then mail metadata. Content grants last, per item.

## What this does not decide

- Pooled Woven data (RFC-077, RFC-097) stays outside: it is another person's
  graph, reached through the agent, and needs its own decision.
- Writing to any connected account. Phase 8 is read-only; writes need a
  separate architecture decision (ROADMAP).
- The relationship proposer (#117), which consumes these measures but is a
  separate design.

## Questions for the owner

1. Should the connections import, which already stores emails, get a
   retroactive grant row as proposed, or should the next run ask first?
2. Is Phase A worth building now, before any connector, as the test of
   whether momentum earns its place?
3. Calendar before mail: agree?
