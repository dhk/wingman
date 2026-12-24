# Release Notes

Newest first. Versions are git tags; `wingman --version` reports the build
you are running (hatch-vcs). Full decision history lives in
[`RFC.md`](RFC.md).

## Christmas Eve 2026: what we have

No socks this year, just features. You can now just sign in: no more guarding a
secret link like it's the last biscuit. This covers everything since v0.6.0
(13 August 2026).

### Things you can use

#### Sign in. That's it.

**What it is:** Invite-only sign-in replaces private secret links.

**Why you care:** There's no magic URL to lose or leak. Your verified account opens your workspace.

**How to get it:** Ask your operator for an invite. Connect Claude and sign in with the invited account.

**PRs:** [#562](https://github.com/dhk/wingman/pull/562), [#564](https://github.com/dhk/wingman/pull/564), [#619](https://github.com/dhk/wingman/pull/619), [#633](https://github.com/dhk/wingman/pull/633)

#### One key, and a running total

**What it is:** All language-model use goes through OpenRouter, recorded per person.

**Why you care:** You set up one key and can see estimated spend. Nothing gets cut off automatically.

**How to get it:** Add your key on your sign-in page, unless your host is paying. Ask Claude about your usage.

**PRs:** [#557](https://github.com/dhk/wingman/pull/557), [#672](https://github.com/dhk/wingman/pull/672)

#### A front door and a test drive

**What it is:** An orientation tool and a walkthrough with no setup.

**Why you care:** You can see what Wingman does before feeding it your life story.

**How to get it:** Ask Claude for the Wingman demo, or for help getting started.

**PRs:** [#427](https://github.com/dhk/wingman/pull/427), [#432](https://github.com/dhk/wingman/pull/432)

#### Interviews in bite-size cards

**What it is:** Short guided interviews, starting with Goals & Friction and Values.

**Why you care:** One card at a time beats a blank page. Nothing is saved until you confirm it.

**How to get it:** Ask Claude to start an interview loop, or run `wingman loop start`.

**PRs:** [#677](https://github.com/dhk/wingman/pull/677), [#683](https://github.com/dhk/wingman/pull/683)

#### Your job hunt has stages now

**What it is:** Seven stages from assessed to offer, rejected or withdrawn. Notes and objectives can also attach to companies and more.

**Why you care:** You know where each opportunity stands, and it only moves when you say so.

**How to get it:** Tell Claude an opportunity has moved on, or ask it to list your opportunities.

**PRs:** [#676](https://github.com/dhk/wingman/pull/676)

#### Find the gaps before the interviewer does

**What it is:** Rubrics and a gap map that compare your profile with an engineering ladder.

**Why you care:** You see what you can back up with evidence, and what you can't yet.

**How to get it:** Ask Claude for a gap map, or run `wingman gap-map`.

**PRs:** [#449](https://github.com/dhk/wingman/pull/449), [#450](https://github.com/dhk/wingman/pull/450)

#### Show Wingman what good looks like

**What it is:** Save good and bad examples with reasons. Relationship-log entries are marked as observed or endorsed.

**Why you care:** Your taste is on record, and drafts you approved aren't mistaken for things people said.

**How to get it:** Ask Claude to save something as a good or bad example.

**PRs:** [#448](https://github.com/dhk/wingman/pull/448), [#431](https://github.com/dhk/wingman/pull/431)

#### Fewer jobs slip past

**What it is:** The whole current job board is scored, not only new postings. Ashby boards work properly.

**Why you care:** A good role you missed last week can still turn up.

**How to get it:** It happens in your overnight run.

**PRs:** [#511](https://github.com/dhk/wingman/pull/511), [#492](https://github.com/dhk/wingman/pull/492)

#### A calmer morning digest

**What it is:** You can complete actions, pause noisy sources, and overnight runs survive partial failures.

**Why you care:** Less repeat noise, and one broken feed doesn't sink the whole run.

**How to get it:** Ask Claude for your digest. Ask it to pause a source you're tired of.

**PRs:** [#470](https://github.com/dhk/wingman/pull/470), [#595](https://github.com/dhk/wingman/pull/595), [#602](https://github.com/dhk/wingman/pull/602), [#689](https://github.com/dhk/wingman/pull/689)

#### Fix your own record

**What it is:** Correct transcription errors. LinkedIn imports update contacts instead of duplicating them.

**Why you care:** Typos don't become part of your career story.

**How to get it:** Ask Claude to correct a profile item, or re-import your LinkedIn export.

**PRs:** [#508](https://github.com/dhk/wingman/pull/508), [#606](https://github.com/dhk/wingman/pull/606)

#### See only what you typed

**What it is:** A view of your own messages, without the machine chatter.

**Why you care:** You can retrace what you asked for. It covers harvested Claude Code transcripts only.

**How to get it:** Run `wingman telemetry show --typed`. Telemetry is opt-in.

**PRs:** [#692](https://github.com/dhk/wingman/pull/692)

### Back-end gibberish and product malarkey

#### Run the server from a chat

**What it is:** A super user can invite, approve and choose funding from Claude. Approving from chat needs an optional server helper.

**Why you care:** Letting someone in no longer has to mean opening a terminal.

**PRs:** [#659](https://github.com/dhk/wingman/pull/659), [#660](https://github.com/dhk/wingman/pull/660), [#662](https://github.com/dhk/wingman/pull/662)

#### The server updates itself at night

**What it is:** A timer redeploys the shared service when `main` has moved, once installed. `wg reload` applies registry changes without a restart.

**Why you care:** Merged work reaches people by morning. A failed build still needs a human.

**PRs:** [#540](https://github.com/dhk/wingman/pull/540), [#680](https://github.com/dhk/wingman/pull/680)

#### One shared service, not one server each

**What it is:** The per-account server setup is retired.

**Why you care:** There's one thing to run and fix.

**PRs:** [#675](https://github.com/dhk/wingman/pull/675)

#### Call transcripts: the plumbing

**What it is:** Source configuration, dry runs, and intake of one Wispr Flow recording file, kept 90 days.

**Why you care:** It's groundwork. The server doesn't fetch recordings yet, and nothing is filed from them.

**PRs:** [#686](https://github.com/dhk/wingman/pull/686), [#691](https://github.com/dhk/wingman/pull/691)

#### Co-pilot: designed, not built

**What it is:** A proposal to let someone you choose help in your workspace, with expiring access.

**Why you care:** Help without handing over the keys. It still needs approval and an independent security review.

**PRs:** [#688](https://github.com/dhk/wingman/pull/688)

#### We wrote down what good looks like

**What it is:** Version 1 of the job-search experience charter.

**Why you care:** Product decisions now have something to be checked against.

**PRs:** [#693](https://github.com/dhk/wingman/pull/693)

#### Release notes get a web page

**What it is:** The website builds a releases page from the release notes file.

**Why you care:** You update one file and the page follows.

**PRs:** [#698](https://github.com/dhk/wingman/pull/698), [#699](https://github.com/dhk/wingman/pull/699)

## Unreleased — since v0.6.0, as of 2026-12-23

v0.6.0 took other people's material in. Since then the work has been letting
people in safely: signing in instead of holding a secret link, one model key per
person, and seeing what it costs.

### Signing in replaces secret links

- **Invite-only sign-in on the shared service (RFC-081).** A verified sign-in,
  not a private URL, selects a person's workspace. An operator can invite by
  email address, and the person is let in the first time they sign in with that
  verified address.
- **Old private links can be retired** one person at a time, and restored.
- **Invite and approve from chat (RFC-085, RFC-086).** A designated super user
  manages invites from a Claude session. Approving from chat needs an optional
  helper installed on the server.
- **Funding is chosen with the invite (RFC-087)**, off unless asked for.
- **The per-account server setup is retired.** Everyone on a shared box uses
  the shared service.

### Keys and cost

- **All language-model use goes through OpenRouter (RFC-088).** Onboarding asks
  for one key.
- **Model use is recorded per person (RFC-084)**, with no content, and shown as
  estimated spend. An operator can list who is above a threshold. Nothing is cut
  off automatically.
- `wingman keys where` and `keys validate` find the key actually being spent,
  and `status` reports a key the provider refused, not only a missing one.

### New in the conversation

- **A front door and a demo.** `wingman_flow` orients a new person;
  `wingman_demo` walks through Wingman with no setup and no network.
- **Guided interview loops (RFC-091).** Short card-by-card interviews, starting
  with Goals & Friction and Values. Captures are saved only when confirmed.
- **An opportunity lifecycle (RFC-076).** Seven stages from assessed to offer,
  rejected or withdrawn, changed only when you say so.
- **Relationships beyond people (RFC-089).** Notes and objectives can belong to
  a company, opportunity, initiative or piece of content.
- **Rubrics and a gap map.** See what your profile can and cannot evidence
  against an engineering ladder.
- **Good and bad examples (RFC-074)**, each saved with the reason.
- **Relationship-log entries say what they are (RFC-073):** observed, in real
  words, or endorsed, a draft you confirmed.

### Research, digest and jobs

- The whole current job board is scored, not only new postings, and Ashby
  postings are read through Ashby's public API.
- Research sources can be paused; failures that persist are raised; a missing
  feed falls back to the publication's index page.
- Digest actions can be completed without hiding later evidence.
- The overnight run no longer fails outright when only some targets fail.
- On a shared box, the overnight run across tenants says a missing workspace
  failed, and says so when every tenant was skipped with nothing enrolled.
- Two digests written in the same second no longer overwrite each other, and a
  bad path for the extra digest copy is reported as a copy error.
- **See only what you typed.** `wingman telemetry show --typed`, or the
  `telemetry` tool's `typed` action, lists your own messages. It covers harvested
  Claude Code transcripts only: Wingman never receives what you type into other
  clients.

### Fixes to your own record

- A transcription error in document-sourced evidence can be corrected (RFC-078).
- LinkedIn contacts are updated rather than duplicated.
- Completeness counts the people and companies you follow, not every contact.

### Running a server

- The shared service can redeploy itself nightly when `main` has moved
  (RFC-092), once an operator installs the timer.
- `wg reload` applies registry changes without a restart.

### Started, not yet usable

- **Call transcript sources (RFC-094).** You can configure sources and do a dry
  run on dropped files. Fetching from Wispr Flow is not built yet.

## v0.6.0 — 2026-08-13

If v0.5.0 was about running wingman *for* other people, v0.6.0 is about
taking **other people's material in** — and being much stricter about what
counts as evidence once it arrives. 42 PRs, RFC-056 through RFC-072, 80 MCP
tools, 1583 tests.

### Three ways in, because material does not arrive one way

- **The interview form, ingested (RFC-069).** Someone fills in a Google Form
  offline, weeks before they ever open a chat window; an operator ingests
  the export into that named tenant's workspace. Routing is by question
  title, because a Forms export carries nothing else back. Nothing is
  written before it is shown: `plan_ingest` is pure and `apply_plan` is the
  only writer, so the thing previewed and the thing applied are computed
  once, by the same code, and cannot disagree. A line that carries a name
  but no reason is **reported, never invented** — 'why' is the only thing
  an interview capture stores as evidence.
- **Call transcripts (#134).** Google Meet's Gemini notetaker produces a
  two-tab export; wingman parses it, resolves participants against the
  calendar invite, and previews. Built against a real transcript, which
  taught us the thing the design most needed: **the speaker labels are
  generated and wrong.** In the first export used, invitee `Chuck Patel`
  is transcribed throughout as "Chuck Norris", and the summary repeats the
  invented surname. So attribution comes from the `Invited` header, a
  speaker who does not match is flagged rather than reconciled, and only
  the Transcript tab is ever quotable — the Notes tab is Gemini's
  paraphrase, and Google's own footer says to check it.
- **The heap, sorted (#113).** Leads arrive in bursts from a phone,
  mid-scroll — a role, the person who posted it, their company. Capture
  stays unconditional; `heap sort` then classifies each drop by URL shape
  (deterministic, because routing has a correct answer), clusters on the
  company, flags near-namesake LinkedIn slugs **without merging them**, and
  routes nothing without confirmation. Screenshots are handed to the client
  to read — see below.

### People can correct their own record (RFC-071)

`wingman profile amend` revises an interview capture in place: the evidence
sentence itself, plus intensity, company reason and value statement. The
item keeps its id, its provenance and its form stamp, and **the previous
wording is retained rather than overwritten**.

The load-bearing detail is what the retained wording is *not*. Keeping it in
`evidence` was the obvious implementation and is wrong: evidence is a set of
independent vouchers, so the person's own earlier sentence would be counted
as a second source corroborating them. It lives in `revisions` precisely so
nothing counting evidence can mistake a revision for support.

### Values that say what is actually true

- **The sign fix (RFC-056).** A value axis took its sign from the
  nomination's `_pro`/`_con` suffix, which produced profiles asserting
  things like *"strongly repelled by honesty"* — the exact opposite of what
  the person said. Sign now comes from a per-item `direction` the model
  states about the evidence it is citing. This was found by reading real
  output, not by a test.
- **What a nomination says you VALUE (RFC-057).** A nomination records a
  verdict about somebody else, and half of them are condemnations by design.
  The interview now asks the positive statement behind it, so axis inference
  reads evidence that is positive *by construction* instead of guessing
  which way a condemnation cuts.
- **A document never corroborates itself (#336)**, and a citation that
  opposes the axis it was filed under now says so.
- **The same captures, read as work (RFC-066)** — a second view of the same
  evidence indexed on how someone operates, not only what they believe.

### The operator channel

- **Message of the day (RFC-065)** is an action ranked above every computed
  one and labelled as an instruction, not a banner — and since RFC-070 it
  stays readable after the shared file has moved on.
- **Question of the day (RFC-067)** is asked to one tenant or all, answered
  in the answerer's own workspace, and is **never evidence**: the operator
  wrote the question, so a citable answer would let a leading question write
  sentences into somebody's career record.
- **Privilege is explicit (RFC-068).** A tenant is unprivileged unless the
  registry says otherwise.

### Research that reaches the open web, and stays gated

The person and company deep-dives (RFC-059) use a narrowly-scoped provider
that is the *only* thing here touching open search; every other research
path still stays inside approved, user-named sources. An approved page can
now be kept as citable prose (RFC-060), opt-in per source.

### The assistant's reading, quarantined (RFC-058)

A commentary corpus for the assistant's analysis of your material — in a
store **no evidence path can reach**. An observation about you is not
something you said, and the two must never be citable from the same place.

### Artifacts, recorded but never published (RFC-061)

The client publishes; wingman records the URL. One row per kind,
replace-not-append. Ordinary systems behaviour, stated once.

### Operational honesty

- **The host manifest (RFC-072).** `wingman host-check` compares a box
  against what the build expects. Reversible file writes apply; anything
  touching systemd, sudo or another account is **reported with its fix
  command and never applied**, and that boundary is structural — a
  report-tier expectation carries no apply callable at all.
- **`upgrade-all` upgrades everything** (#375) — every account's CLI first,
  then the shared process, with partial runs named rather than silent.
- **`tenant overnight` isolates for real** (#387). It caught only
  `IngestError` while promising to survive "a corrupt workspace, a network
  error, whatever", so one bad database silently cost every tenant after it
  in registry order their whole night's work.
- **Screenshots are read by the client** (#392), not by a vision model
  wingman does not have. Reads are confined to the workspace, because a
  heap item is user-typed text and every tenant's server runs as the same
  Unix user.
- **Root leaves no bytecode** in somebody's tool store (#377), and pushing
  to a branch whose PR already merged is now refused outright (#182).

## v0.5.0 — 2026-08-10

Wingman became something you can run *for other people*. 152 PRs, RFC-032
through RFC-055, 71 MCP tools, 1120 tests.

### One process, many people (RFC-048)

- **Shared multi-tenancy.** Wingman used to mean one install per person —
  a Unix account, a port, a systemd unit each. That shape doesn't scale
  past a couple of friends, and every instance drifted independently. One
  process now serves every tenant: share-nothing data (a SQLite workspace
  per person, never a shared table), a capability token per tenant, and a
  registry at `/etc/wingman/tenants.toml` naming who exists. Adding
  somebody is `wingman-add-tenant.sh <slug>`; they get two links and
  install nothing.
- **Tokens rotate without a restart.** `wingman tenant rotate-token`
  writes the new token and SIGHUPs the process, which re-reads the
  registry in place — a restart would drop every other tenant's in-flight
  connections, which is why the per-instance restart button was withdrawn
  (RFC-041).
- **Persona carve-off (RFC-049, RFC-054).** Coach someone inside your own
  workspace, then hand them their own: every claim captured under their
  persona is rehomed as their first-person profile, with honestly-labelled
  placeholder evidence rather than a copy of your private capture notes.
  Phase 2 merges into a workspace that already has data, surfacing genuine
  contradictions as conflicts instead of overwriting them.
- **Operator surfaces.** `wingman tenant urls` prints the roster,
  `wingman-host-status` shows every instance on the box and what's stale,
  and the shared process declares itself to the host service registry
  (#288) so two services cannot silently claim the same port or path.

### The read surface (RFC-033)

A small web UI for the things a chat window is bad at: glancing, and
files. Uploads at the top, everything Wingman has written underneath.
The **profile page** (#284) shows each claim with its evidence and its
lineage, and names what is still missing *and what the gap costs* —
"no roles, so nothing here shows tenure or seniority", not "Roles: 0".
`profile_html` returns it as a standalone document you can keep.

### Knowing what you want, and what you're worth

- **Job criteria and scoring (RFC-035).** A short interview across five
  areas becomes a document every new posting is scored against —
  embedding recall, then a judged brief that cites the criteria it used.
- **Requirement resolution (RFC-036).** Answers you give while working
  through an application are captured as evidence and recalled before you
  are asked the same thing again.
- **Value dimensions (RFC-050/051/052).** Nominations now carry sentiment
  intensity and a company-reason taxonomy; `wingman values` infers a small
  set of named value axes from them — the model proposes axes and cites
  which captures support each, ordinary code does the scoring — and
  `values-chart` renders them as a self-contained SVG radar chart.
- **Relationship objectives (RFC-037).** A thesis per person, a tickler
  that fires on the intersection of fresh material and a stated objective,
  and a log of what actually happened — all citable evidence for the next
  conversation.

### Evidence that survives real documents

Three separate ways the evidence gate was rejecting true claims: PDFs that
extract without spaces (#278), typographic punctuation that differs from
what the model quoted (#280), and résumés whose roles were never extracted
with structure at all (#269). Profile items can now be re-kinded (#273)
and renamed (#282) without losing their lineage, for the other half of a
mis-capture.

### Keys, config, and whose key wins

The key ladder got a canonical home — `~/.config/wingman/secrets.env` and
`wingman.env`, split by whether a value is a secret (RFC-046), with a
global tier for shared credentials (RFC-047). And a reversal worth calling
out: **a key you provide now outranks the operator's environment**
(RFC-019a/RFC-034a). The original precedence made a hosted tenant's own
key silently unused, which is an attribution problem as much as a
correctness one — your spend should be yours.

### Operability, and checks that can fail honestly

- **`wingman-ctl`** (`wg`): status, start/stop, upgrade, `redeploy-shared`
  for the shared process, and `upgrade-all` — which means everything on
  the box (RFC-042, #375): each account's own CLI first, since that
  interrupts nobody and proves the tree builds, then the shared
  multi-tenant process, whose restart briefly cuts every tenant off.
- **`wingman doctor --deep`** (RFC-039) walks a guided diagnostic ladder
  instead of printing a wall of state.
- **Installs are pinned to `uv.lock` and verified** (#302, #319) — passing
  `--constraints` is not the same as having been pinned, so the install
  now checks, and refuses to report success when the deployed versions
  are not the tested ones.
- **The changelog knows when it is stale** (RFC-038, #202). It once went
  61 PRs behind and reported a confident "0 new", which a downstream agent
  relayed as fact. Freshness is now measured in commit *distance* — a
  stamped commit sha can never equal the sha of a build containing it, so
  that check warned after every correct regeneration — and the note says
  how many merges are missing.
- **Google Drive push (RFC-053).** Finished backups and digests can go to
  your own Drive, per-account device-code OAuth, closed files only. The
  live workspace stays local and single-writer, exactly where RFC-002 and
  RFC-006 put it.

### Isolation defects, found and fixed

Retiring the per-account instances removed the Unix account as an
isolation backstop, which raised the stakes on three defects a review had
found and nobody had filed. A duplicate capability token silently swapped
tenant identity — one person reading another's workspace, no error
anywhere — and now fails closed. A malformed registry crashed the whole
process through the SIGHUP handler on the next ordinary token rotation.
And `os.kill` could surface a traceback from a command that had already
written its token. (#327, #328, #329)

## v0.4.0 — 2026-07-20

One day, one theme: wingman got honest about documents that change and
lists that repeat. Eight PRs (#73–#79, #82–#83), RFC-026 through RFC-031,
48 MCP tools, 370 tests.

### The source-of-truth workflow actually works now

- **Markdown-normalized ingestion (RFC-026).** Hard-wrapped Markdown broke
  imports: the model quotes the sentence it reads, and the byte-for-byte
  evidence check couldn't find it across a line wrap — rejecting exactly
  the strongest, longest achievements. `.md` files are now normalized at
  extraction (wraps rejoined, blockquote/bold/backtick markers dropped,
  structure preserved), and every verbatim evidence gate — resume ingest,
  job requirements, POV stances, outreach quotes — matches whitespace-
  insensitively. Content still must match character for character; only
  wrapping is forgiven. This also fixes the same latent failure for PDFs.
- **Document lineage: re-ingest updates instead of piling up (RFC-028).**
  Re-ingesting an edited resume used to store every rewording as a
  side-by-side conflict ("BigQuery ×3"). Source records now carry the
  document's filename identity: a newer version's changed claims replace
  that document's own earlier ones (`Updated`), dropped claims retire
  (`Retired`), and stale conflict piles drain automatically on the next
  re-ingest. Claims vouched for by a *different* source still conflict —
  a document only speaks for itself. The database migrates itself on
  first open, retroactively, so existing workspaces heal too.
- **Profile management (RFC-027).** The Phase 1 "manual correction
  workflow" that never shipped: `wingman profile list / rm / resolve /
  clear` (MCP `profile_manage`), with git-style id prefixes. `resolve`
  converges every duplicate to the one row you pick; every mutation
  re-renders `career.md`/`career.json`.

### Companies without fictional bylines

- **Company-attached feeds (RFC-029).** `wingman company add-feed
  "Cursor" <url>` follows a company blog with zero people involved — no
  more placeholder humans. Posts are organization-attributed, flow into
  dossiers, themes, news, and search, and overnight runs fetch them for
  followed companies. The system-owned anchors underneath are invisible
  in people listings and travel correctly through company rename/delete.

### The application loop learns

- **The answer bank (RFC-030).** Answers refined during applications used
  to evaporate with the conversation. `wingman answers` (MCP
  `answer_bank`) persists the settled result — question, your confirmed
  wording, and the company/role/date it was refined for — and recalls it
  when a similar question appears for a different role. The connected
  client's protocol: surface similar banked answers first, iterate with
  you (AskUserQuestion) until *you* confirm, never bank a one-shot draft.
- **Digest triage (RFC-031).** Uninteresting actions no longer roll over
  forever. Every digest action carries a stable key; `wingman actions
  mute / snooze / unmute / list` (MCP `action_triage`) records your
  reversible verdicts, overnight applies them before the cap, and the
  digest says how many it suppressed — the filter is never silent. The
  agent walks the list with you (Keep / Mute / Snooze per item) and is
  barred from muting on its own judgment: your verdicts are the
  filtering logic.

### Docs

- `docs/SERVER.md`: run wingman on an always-on Ubuntu server — systemd
  timer for overnight, the MCP server as a service, reachable from
  claude.ai via Tailscale.
- `docs/RESEARCH-COUNCIL-DESIGN.md`: the multi-engine research council
  design, recorded (implementation destined for alexandria, issue #75).
- `ROADMAP.md` refreshed to reality; the competitive research decision
  memo is linked from it.

### Upgrading

`git pull && uv tool install --reinstall .`, restart any running MCP
server (Claude Desktop: full Cmd-Q). First workspace open migrates the
lineage column automatically. Then re-ingest your source-of-truth resume
once: expect `Updated`/`Retired` counts, zero new conflicts, and the old
conflict pile gone.

## v0.3.0 — 2026-07-19

The release where wingman became a daily operator: from "analyze what I
give you" to "watch what I care about and have answers ready." PRs
#29–#72, RFC-014 through RFC-025, 44 MCP tools, 326 tests.

### Watch and wake up to a briefing

- **Company follow + overnight (RFC-018).** `wingman company follow`
  enrolls a company (approved research sources, themes, dossier);
  `wingman overnight` deep-refreshes everything enrolled and writes the
  morning digest — ending in an **action list**: what to do, why now,
  who it's about, on what evidence, with runnable commands attached.
  `wingman digest` is the one-word morning read (`latest.md` is always
  the newest).
- **Approved-source research (RFC-015).** Adding a source IS the
  approval: research fetches exactly the pages you named, snapshots
  them, and reports deterministic diffs — new careers links surface as
  signals, not surprises.
- **Company themes (RFC-016).** Model-synthesized company POV, validated
  quote by quote against stored documents, riding the same `__company__`
  card machinery as people.
- **People news + make-it-so.** Relevance-filtered headlines (RFC-014),
  and `wingman miso` — one command that runs a person or company's whole
  pipeline; watchlists cycle it.

### From signal to application

- **`wingman assess --url` + application packs (RFC-024).** Fetch a
  posting straight from its URL, get the cited fit brief, then `wingman
  pack` composes the application pack: fit summary with evidence,
  cover-letter fodder quoting your own profile verbatim, and the
  company intelligence already in the workspace. Signal → assessment →
  pack in three commands.

### Find anything, trust everything

- **Unified search (RFC-022).** `wingman search` sweeps every store —
  your corpus, people's writing, stances, news, research, digests,
  briefs — keyword plus a semantic pass, interleaved by rank.
- **Warmth signal vector (RFC-020) and people/company manage
  (RFC-021).** The relationship score decomposed into named signals;
  rename/delete/fix for people and companies.
- **Resume intake for real files.** PDF, DOCX, LaTeX, and link-accessible
  Google Docs/Drive URLs (#29).
- **Print-ready exports.** Letter-format artifacts styled by the site
  design system; the person page as a 2×2 briefing dock; outreach briefs
  with purposes, stance dimensions, and intro bullets — never sent by
  wingman (RFC-006 stands).

### Operate it like software

- **Remote MCP (RFC-017).** `wingman-mcp --http`: loopback streamable
  HTTP behind a capability-path token — the transport claude.ai
  connectors speak.
- **Keychain-backed keys (RFC-019).** `wingman keys` stores API keys in
  the macOS Keychain; environment variables always win; secrets never
  land in files, logs, or telemetry.
- **Backup/restore.** Dated workspace tarballs with retention (#43).
- **Opt-in local telemetry (RFC-023).** A usage journal in your own
  database — CLI invocations, MCP calls, harvested transcripts — with
  no transmitter, plus always-on secret scrubbing.
- **Version stamping (#59)** via hatch-vcs, surfaced in `--version`,
  status, doctor, and MCP startup.
- **Feature-request capture (RFC-025).** "feature request: …" becomes a
  previewed, confirmed GitHub issue via your own `gh` auth — the first
  gated external write; outreach never-sends remains absolute.

### Hardening

An external code review (issues #62–#71) was remediated in full (#72):
SSRF guard on every fetch (private/loopback/link-local addresses
refused, redirects included), credential scrubbing at telemetry's single
write choke point, the HTTP token kept out of access logs, FTS
crash-proofing for `C++`/`AND`-shaped queries, and integrity fixes
across person merge and company rename/delete. Each finding carries a
regression test.

### Docs

`docs/INSTALL.md` (install → keys → MCP → operate), `docs/WALKTHROUGH.md`
(download to POV doc, guided), rewritten README, and the competitive
research pass: two independent ~30-comparator landscape studies plus the
decision memo in `docs/research/`.
