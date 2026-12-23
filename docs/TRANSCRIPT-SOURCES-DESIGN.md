# Transcript sources — find, fetch, summarize, extract

Status: approved for implementation. Nothing here is implemented yet.
Decided by owner (2026-11-11): the scheduled sweep stages proposals; nothing is filed until a human approves.
Scope decided by owner (2026-11-11): v1 covers Gemini notes and Wispr Flow only. Twilio is out; Zoom is deferred.

## Problem

Real conversations are the richest career signal Wingman never sees. Today
`ingest_transcript` takes one Gemini export, one file at a time, with the
client supplying the bytes. The user wants Wingman to go and *find* new call
transcripts in the apps they already use (Wispr Flow and Gemini meeting notes in
Drive; others later), summarize them, and pull out what matters — and to say once,
in configuration, where their transcripts come from.

## The constraint that shapes everything

Connectors (Wispr Flow, Google Drive) are authenticated **in the Claude
client**. The Wingman server (lobster, the shared multi-tenant process) has no
credentials for them, and AGENTS.md invariants 3 and 4 (local-first, least
privilege) argue against giving it any in v1. So the feature splits:

| Layer | Owner | Responsibility |
| --- | --- | --- |
| Sweep orchestration | Claude client (a skill, `transcript-sweep`) | Read config, call each source's connector tools, hand text to Wingman |
| Config, ledger, parsing, extraction, filing | Wingman server | Deterministic everything; model only for extraction |

This also means the existing 06:00 host-side overnight run **cannot** do the
fetch. A scheduled Claude task runs the sweep instead (see Triggering).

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

- No credentials in config. Connector auth stays in the client.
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
- `wispr_flow` — `get_meeting` returns transcript text, attendee list and
  calendar link; prefer the transcript over the auto-summary (the Wispr
  tool descriptions say the same: summaries are lossy).
- Zoom (VTT/cloud transcript) is deferred; not in v1.

Carry forward the existing hard rules: only transcript turns are anybody's
words; notes/summaries are the tool's paraphrase and stay labelled as such;
speaker labels that don't match a known participant are reported, never
reconciled.

## What a sweep leaves alone

Both rules come from the Babel Fish capture pilot, and apply before any text
reaches Wingman or a model.

- **Not ready yet.** A Wispr Flow recording with an empty summary, or one that
  ended less than 30 minutes before the sweep, may still be being written. It is
  listed as deferred, nothing is recorded for it, and the next sweep picks it up.
- **Health-related recordings are link-only.** Only the source's link and the
  date are kept: the title is withheld, no content is copied, and nothing is
  extracted. The sweep in the client makes this call, and says how many it held
  back. When it is unsure, it holds the recording back and asks.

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
3. **People and company facts** — each must cite a verbatim turn (timestamp +
   speaker). Facts without a supporting quote are dropped by a deterministic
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
on actions that already exist, and `opportunities_list` is read-only. The sweep
therefore writes only to a new, separate **proposal store**, with its own
approve and reject operation.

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
needs a second, explicit step that looks up each invitee (attendee email first)
among the workspace's people. A confident speaker match is not enough to file
against a person record: the reviewer sees the proposed recipient, and an
ambiguous or missing match becomes a question, never a guess.

## Triggering

- **On demand:** "process my calls" runs the skill over enabled sources.
- **Scheduled:** a scheduled Claude task runs the same sweep nightly and
  *stages* a review queue. It never files. Next morning the digest shows
  "N calls waiting for review". This preserves invariant 1 (human approval
  before any write that matters) while meeting "just have it done".
- Host-side overnight cannot fetch (no connector auth). Server-side pollers
  with their own OAuth are an explicit later decision, not v1.

## Privacy

Calls contain *other people's* words. Local-first applies: originals archived
in the workspace inbox; transcript bytes and extraction output withheld from
telemetry (same as `ingest_transcript` today). Extraction sends transcript
text to the configured model provider — say so in the source `test` output
and in setup docs. Per-source `enabled` plus per-sweep preview gives the user
a hard stop. Consider a `redact_participants` option and a note about
recording-consent norms.

## Vertical slices

1. Config tool + ledger, with a `file_drop` source and the `test` dry run.
2. Generalized `Transcript` + Wispr Flow adapter + extractor + proposal store
   with versioned approval.
3. Gemini-in-Drive discovery through the same path.
4. `transcript-sweep` skill + scheduled staging task + digest line.

Deferred: Zoom adapter. Out of scope: Twilio call recordings.

Each slice ships something usable alone.

## Decisions (owner, 2026-12-23)

- **Review is proposal by proposal.** A sweep's proposals are shown together,
  and each one is approved or rejected on its own.
- **Originals are kept for 90 days**, counted from when they were fetched, then
  deleted. They can be fetched again from the source service. What was approved
  stays, with its quoted turns, content hash, source ID and external ID, so a
  later re-fetch can be checked against what was reviewed. A proposal still
  pending when its original is deleted cannot be approved without a re-fetch.
- **Extraction counts against the tenant's spend**, tracked like other model use
  (RFC-084).
