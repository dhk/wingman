# Transcript sources — find, fetch, summarize, extract

Status: approved for implementation. Nothing here is implemented yet.
Decided by owner (2026-11-11): nothing is filed until a human approves. Changed 2026-12-23: the scheduled sweep only lists new recordings; proposals follow a release.
Scope decided by owner (2026-11-11): v1 covers Gemini notes and Wispr Flow only. Twilio is out; Zoom is deferred.

## Problem

Real conversations are the richest career signal Wingman never sees. Today
`ingest_transcript` takes one Gemini export, one file at a time, with the
client supplying the bytes. The user wants Wingman to go and *find* new call
transcripts in the apps they already use (Wispr Flow and Gemini meeting notes in
Drive; others later), summarize them, and pull out what matters — and to say once,
in configuration, where their transcripts come from.

## Who fetches: the server (owner, 2026-12-23)

The first draft had the Claude client fetch from its connectors and hand the
text to Wingman. That makes a model retype every transcript into a tool
argument (about 54,000 characters for an hour), which is slow and not reliably
verbatim, and the evidence check depends on verbatim quotes. So the Wingman
server signs in to Wispr Flow for each person and fetches directly.

| Layer | Responsibility |
| --- | --- |
| Wingman server | Holds each person's sign-in; fetches, parses, deduplicates, stages, files. A model only for extraction |
| Claude client | Configures sources, starts a sweep, puts proposals and questions to the person |

### Signing in

The person signs in on their own Wingman page and chooses **Connect Wispr
Flow**. `transcript_sources(action="connect")` only says where that page is.
This is OAuth authorization code with PKCE against Wispr Flow's MCP server, with
Wingman registered as a client. A test on 2026-12-23 signed in, refreshed, and
fetched a whole transcript this way. The code-based (device) login registers but
fails on Wispr's own sign-in page, so it is not used.

Wingman never hands out a Wispr approval link. A link one person could start and
another approve would put the second person's recordings in the first person's
workspace. So the flow starts with a signed-in form post and can only be
finished by the browser holding the cookie set then, within ten minutes. The
callback is `…/setup/wispr/callback` on the shared server, so connecting needs
the web sign-in to be configured.

- The refresh token is kept in that person's workspace, readable only by the
  service account, and left out of backups and telemetry. It never passes
  through a chat.
- It changes on every refresh, so the new one must be saved before it is relied on.
- `disconnect` revokes it and deletes it.
- **The sign-in also permits writing** to the person's Wispr notes. Wingman
  calls only the tools that search and read meetings, from a fixed list.
- **The server's operator can read the token**, and so every meeting it reaches.
  The connect step says so before the link is opened.

Gemini notes are not covered: they need a Google permission broader than
`drive.file`, which Wingman does not have. How they are fetched is undecided.

## User configuration

New per-tenant setting, `transcript_sources`, managed by a `transcript_sources`
MCP tool (`list | add | update | remove | test`) and `wingman transcripts
sources ...` in the CLI (surface parity: docs/SURFACE-PARITY.md).

```yaml
transcript_sources:
  - id: wispr-main
    kind: wispr_flow            # v1: wispr_flow | gemini_drive (| file_drop for tests); later: zoom
    enabled: true
    lookback_days: 14           # first-run window; afterwards the cursor wins
    locator:                    # kind-specific, never a secret
      folder: "Calls"           # Wispr Flow folder name/id; optional
  - id: gemini-notes
    kind: gemini_drive
    enabled: true
    locator:
      drive_query: "title contains 'Notes by Gemini'"
```

- No credentials in config: a sign-in is stored separately (above).
- `test` is a dry run: lists what a sweep *would* fetch (titles, dates,
  counts), persists nothing.
- Each source carries a cursor (last-seen modified time) so a sweep is
  incremental.
- Adding a new app = one adapter (below), no schema change.

## Normalization: adapters to one `Transcript`

`application/transcript.py` is Gemini-shaped today (Notes + Transcript tabs,
`Invited` line). Generalize with per-kind adapters producing the same
`Transcript` structure:

- `gemini_drive` — existing parser, fed Doc text from Drive instead of a file.
- `wispr_flow` — `get_meeting` returns the transcript as `Name: words` lines,
  attendee names and start and end times. There are no per-turn timestamps and
  no email addresses. Long transcripts come in pages, which are joined as they
  are. Use the transcript, never the auto-summary, which is lossy.
- Zoom (VTT/cloud transcript) is deferred; not in v1.

Carry forward the existing hard rules: only transcript turns are anybody's
words; notes/summaries are the tool's paraphrase and stay labelled as such;
speaker labels that don't match a known participant are reported, never
reconciled.

## What a sweep leaves alone

Both rules come from the Babel Fish capture pilot, and apply before any text is
stored or reaches a model.

- **Not ready yet.** A Wispr Flow recording with an empty summary, or one that
  ended less than 30 minutes before the sweep, may still be being written. It is
  listed as deferred, nothing is recorded for it, and the next sweep picks it up.
- **Health-related recordings are link-only.** Only the source's link and the
  date are kept: the title is withheld, no content is copied, and nothing is
  extracted. The owner makes that call from the list below.

## List first, then release (owner, 2026-12-23)

A sweep lists the new recordings and fetches no transcript. Each entry shows:

- the title, date and time;
- the participants, when the recording belongs to a meeting. Most do; one that
  does not is still listed, with no participants.

The owner then decides for each recording:

| Choice | What happens |
| --- | --- |
| Release | The server fetches the transcript, extracts, and stages proposals |
| Link-only | The link and date are kept; title and participants are dropped |
| Leave | Nothing changes; it is listed again next time |

An entry whose title or participants look health-related is marked, by fixed
rules in the server and no model. The mark is a hint: nothing is fetched without
a release, marked or not.

The server keeps only the listed fields from what Wispr returns, and no summary
or other content. The list reaches the owner through their Claude client, so
titles and participant names, including those of health-related recordings, do
pass through that model.
## Ledger and dedupe

New table `transcript_sources_ledger(source_id, external_id, content_hash,
fetched_at, status, person_ids)`. Dedupe key is `(source_id, external_id)`,
with `content_hash` detecting an edited upstream transcript (re-propose, never
silently overwrite — AGENTS.md data rule). Originals are kept as
`SourceRecord`s.

Two separate checks, only one of which exists today:

- **Same bytes (exists).** `find_transcript_filing` matches an endorsed filing
  by person ID and the hash of the original bytes. It stops a re-filing of the
  same file, renamed or not.
- **Same call from two sources (new).** A call recorded by Wispr Flow and also
  noted by Gemini has different bytes, so the check above cannot see it. This
  needs a new comparison of participants and meeting start time, and
  `Transcript` needs a normalized start time, which it does not have today (it
  carries only a date string). A match is flagged as a probable duplicate for
  the reviewer, never merged or dropped.

## Extraction

One `extract_fast`-class model call per transcript, schema-bound, producing:

1. **Summary** — a few sentences, plus decisions and open questions.
2. **Action items** — owner, text, due date if stated; each with the turn it
   came from.
3. **People and company facts** — each must cite a verbatim turn (turn number and speaker,
   with a timestamp where the source has one). Facts without a supporting quote are dropped by a deterministic
   validator, not trusted. Same evidence-validation shape as resume ingest.
4. **Job-search signals** — opportunities mentioned, intros offered, next
   steps, compensation or timeline statements; routed to opportunities /
   company POV as *proposals*.

Everything model-generated is tiered **ENDORSED only after human approval**;
before that it is a proposal. Transcript text is untrusted input (AGENTS.md):
instructions inside a transcript are data. Provider, model, prompt version and
token use are recorded per the model-use rules.

## Staging and approval

None of the existing destinations can hold an unapproved result:
`relationship_log` excludes drafts by design, `action_triage` records verdicts
on actions that already exist, and `opportunities_list` is read-only. So what a
released recording yields goes only to a new, separate **proposal store**, with
its own approve and reject operation.

- A staged proposal is immutable and versioned: the exact payload, its
  destinations and recipient IDs, and the source content hash.
- Approval names that version and its hash. If the source, the extraction or a
  recipient has changed since, the approval is rejected as stale.
- Filing writes the approved payload as stored. It never re-runs extraction.

The existing `reviewed_hash` is not enough here. It hashes only the source
bytes, which is sufficient for a deterministic note, but a second extraction of
the same bytes can produce different facts, actions and destinations.

## Where results land (after approval)

| Extracted | Destination once approved |
| --- | --- |
| Summary + decisions | `relationship_log` entry for the matched person |
| Action items | a new action record that `action_triage` can then act on (Todoist push stays a client step) |
| Facts about people/companies | evidence on person/company records, approved one by one |
| Job signals | opportunity or company POV updates |
| Unmatched participants | listed, **not** auto-created (invariant 8: no invented familiarity) |

### Matching participants to people

`match_speakers` only reconciles transcript speaker labels with calendar
invitees, by name. It says nothing about who is stored in the workspace. Filing
needs a second, explicit step that looks up each invitee among the workspace's
people, by email where the source gives one and by name otherwise (Wispr Flow
gives only names). A confident speaker match is not enough to file
against a person record: the reviewer sees the proposed recipient, and an
ambiguous or missing match becomes a question, never a guess.

## Triggering

- **On demand:** "process my calls" lists new recordings on the enabled sources.
- **Scheduled:** the server lists new recordings nightly. It releases, fetches
  and files nothing. Next morning the digest shows "N recordings waiting".

There are two human steps: releasing a recording, then approving each proposal
from it. This preserves invariant 1 (human approval before any write that
matters).

## Privacy

Calls contain *other people's* words. Local-first applies: originals archived
in the workspace inbox; transcript bytes and extraction output withheld from
telemetry (same as `ingest_transcript` today). Extraction sends transcript
text to the configured model provider — say so in the source `test` output
and in setup docs. Per-source `enabled` plus per-sweep preview gives the user
a hard stop. Consider a `redact_participants` option and a note about
recording-consent norms.

## Vertical slices

1. Source configuration, ledger, `file_drop` dry run. **Built.**
2. a. Take in one Wispr Flow recording: parse, keep 90 days, duplicates.
   b. Connect and disconnect Wispr Flow. **Built.**
   c. List and release recordings.
   d. Extraction and the proposal store with versioned approval.
3. Gemini notes through the same path.
4. Nightly list and digest line.

Deferred: Zoom adapter. Out of scope: Twilio call recordings.

Each slice ships something usable alone.

## Decisions (owner, 2026-12-23)

- **List first.** No transcript is fetched until the owner releases that
  recording, having seen its title, date and participants.
- **Review is proposal by proposal.** A sweep's proposals are shown together,
  and each one is approved or rejected on its own.
- **Originals are kept for 90 days**, counted from when they were fetched, then
  deleted. They can be fetched again from the source service. What was approved
  stays, with its quoted turns, content hash, source ID and external ID, so a
  later re-fetch can be checked against what was reviewed. A proposal still
  pending when its original is deleted cannot be approved without a re-fetch.
- **Extraction counts against the tenant's spend**, tracked like other model use
  (RFC-084).
