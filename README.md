# Wingman

Wingman is a local-first, AI-assisted career intelligence system.

It helps a human:

- build a canonical, evidence-backed professional profile;
- assess opportunities against real experience;
- research companies and hiring signals;
- identify credible warm introduction paths;
- prepare differentiated outreach and interviews;
- decide which actions deserve attention next.

Wingman is **not** an autonomous job application bot. It is a
human-in-the-loop decision-support system: models propose, deterministic
code validates every claim against verbatim evidence, and nothing —
no message, application, or external write — ever leaves the machine
without you doing the sending (RFC-006). The whole workspace is one SQLite
file plus an inbox and reports folder on your disk.

## Start here

- **Someone else is running Wingman for you?** You install nothing —
  [**docs/WALKTHROUGH-HOSTED.md**](docs/WALKTHROUGH-HOSTED.md) starts from
  the two links they sent you and never mentions a terminal.
- **[docs/WALKTHROUGH.md](docs/WALKTHROUGH.md)** — introduction and a
  guided first session: download → install → keys → MCP server → CLI →
  Claude Code → Claude Desktop → your data and people → an evidence-backed
  POV document.
- **[docs/INSTALL.md](docs/INSTALL.md)** — install & operations:
  requirements, Keychain-backed keys, MCP from Claude Code / Desktop /
  claude.ai, scheduling overnight runs, backups, troubleshooting.

- **[Manual LinkedIn/Woven refresh](docs/LINKEDIN-WOVEN-MANUAL-SYNC.md)** — tenant scope, import order, verification, and current prerequisites.

Impatient version:

```bash
uv tool install git+https://github.com/dhk/wingman
wingman init && wingman doctor
wingman demo        # guided tour on real public data, isolated workspace, no keys
```

## What it does

**Profile & corpus.** Resumes (Markdown, text, PDF, DOCX, LaTeX, Google
Docs URLs) become a cited canonical profile; every accepted claim carries a
verbatim quote, every unsupported one is rejected visibly. LinkedIn exports
add positions, skills, and recommendations with `wingman ingest-linkedin`.
Separately, `wingman people import-connections` seeds the watchlist from your
connections (including private contact identifiers and emails; excluded from
published person reports). Imports preserve existing canonical values and
report ambiguous identities or contradictory values for review. Private
backups include these identifiers; authorized Drive backup uploads transmit
them too (`backup --no-drive` / MCP `drive=False` keeps a backup local).
Your own writing becomes
a searchable evidence corpus (`wingman evidence "kafka migration"`).

Your POV card (`wingman pov --refresh` / MCP `my_pov(refresh=True)`)
uses up to 20 corpus documents and active interview captures. Corpus writing
is ordered by publication date, falling back to ingestion date when no publication
date is known; interview captures use their capture date. Equal dates break by
document ID. Each card lists the IDs and titles supplied to synthesis, including
documents that produced no cited stance. Stored reads retain that input list;
older cards show “input list unavailable” until rebuilt. Inputs are excerpts
(up to 6,000 characters each), not a guarantee of a stance or exhaustive corpus
coverage. Rebuilds replace the previous card and retain at most six validated
stances. Evidence search still searches independently of this selection.

**Opportunity assessment.** `wingman assess job.md` — or `wingman assess
--url <posting>` straight from a careers page — extracts requirements with
verbatim quotes and judges each met / partial / gap / unknown, citing only
real profile items; unsupported verdicts are downgraded by deterministic
validation. `wingman pack "staff mle"` then composes the application pack
for an assessed role: the cited fit summary, cover-letter fodder quoting
your own evidence verbatim (you write the letter, in your voice), and the
company intelligence the workspace already holds (RFC-024).

**People intelligence.** Watch the people you read: Substack, any RSS/Atom
feed, or feed-less blogs via their index page with honest org attribution
(RFC-011); fetches happen only when you ask (RFC-009). POV cards distill
what a person believes into stances — values / attitude / technical /
strategy — each kept only if its quote appears verbatim in their stored
writing. Embedding similarity finds who thinks like you (`people similar`,
`people like`); a deterministic warmth score names your actual signals;
news snapshots pull recent mentions (query disclosed: name + company go to
the provider, RFC-014).

**Company intelligence.** Companies are seen through the writing of their
people and blogs: similarity, deterministic dossiers with
`[fact]`/`[inference]` labels, model-synthesized themes validated
quote-by-quote (RFC-016), and approved-source research — you name the
careers page or newsroom, `wingman company research` diffs it, and new
links are the hiring signal (RFC-015). New sources labelled `about` retain
prose by default; existing `about` sources are enabled once on upgrade,
and their next research fetch keeps the text. `--no-retain` opts out
afterward. Other labels need `--retain` to
keep prose as citable evidence too, so a values page can be
quoted rather than only hashed (RFC-060) — same page, same one GET. New
job links get judged against `job-criteria.md` automatically (RFC-035);
`wingman company score-board "Acme"` scores EVERY link a watched page
currently shows, not just what's new since the last diff, for the postings
that predate the criteria doc or the watch itself (RFC-078, #488).

**Outreach support.** `wingman people brief` builds purpose-shaped talking
points (introduction / reconnection / job / advice) that must cite a POV
stance exactly *and* quote your corpus verbatim, plus intro bullets you
compose into your own voice. Wingman drafts raw material; it never writes
your message and never sends anything.

**Orchestration.** `wingman make-it-so "Jane"` (alias `miso`) runs
everything for one target, honestly reporting each step. Watchlists cycle
groups. `wingman company follow "Acme" --url https://acme.com` assembles a
standing focus in one act, and `wingman overnight` deep-refreshes
everything followed into a dated digest ending in an action list
(what / why / who / evidence) — schedule it and wake up to marching
orders (RFC-018). `wingman digest` shows the newest one (`--open` pops
it in your viewer), `latest.md` is a stable pointer for scripts and
editor tabs. `wingman overnight --out ~/Desktop` writes an additional copy
where you look; the canonical digest always stays under `reports/digests/`,
where `wingman digest`, `digest --open`, and search can find it.
`wingman digest` has no `--out` option. A failed additional copy is reported
separately after the run summary and any configured Drive push; the canonical
digest remains available, and the command exits non-zero.

**Search.** `wingman search "semantic layers"` answers "what does the
workspace know about X" in one call — corpus, people's writing, POV
stances, news, research links, and briefs in a single ranked list, every
hit attributed, dated, and sourced. Keyword matching plus a semantic pass
that finds documents matching by meaning (`[semantic]` hits carry their
similarity score). The semantic pass embeds the query — with voyage
configured that text goes to the provider, the same egress as `embed`;
with the local `hashed` provider nothing leaves the machine (RFC-022).

**Delivery.** Print-ready US-Letter exports styled by the site design
system: career one-pager, company dossier, and a landscape 2×2 person
briefing dock (brief | POV | background | news) with clickable sources;
`wingman export person --html` adds a tabbed on-screen page that still prints
as the 2×2. Career and company exports produce Markdown. Render
with `npx md-to-pdf` — every export prints its exact render command.

**Plumbing.** `wingman keys` stores API keys in the macOS Keychain, and
every entrypoint hydrates them at startup — no secrets in config files
(RFC-019). `wingman backup` / `restore` move the workspace as dated,
retention-pruned tarballs safe to put in a synced folder. `wingman sync`
is the light daily fetch-and-embed. `wingman telemetry on` starts an
opt-in, local-only usage journal (CLI invocations, MCP tool traffic,
harvested Claude transcripts — RFC-023); `telemetry show/export` read it
back. `telemetry show --typed` lists only what you typed, from harvested
Claude Code transcripts (other clients never send Wingman your words). Default off; nothing is ever transmitted.

## Use from Claude (MCP)

`values_chart()` returns its SVG inline for the chat client to render, without
a server filesystem path. The client must render the supplied SVG; it is not
shown automatically by every client. Charts above 100 KB stop inline delivery
and ask the user to seek operator help. `wingman values-chart` still writes a
local SVG and supports `--out`; MCP output stays inside the workspace.

CLI and MCP share application operations, with explicit gaps and local-only
controls recorded in the [surface parity ledger](docs/SURFACE-PARITY.md).
The inventory test requires a decision for every command and tool; it does
not claim that a documented gap is implemented.
Client-dependent file imports accept actual attachment bytes through `ingest_resume_file`,
`ingest_linkedin`, `ingest_transcript`, and `corpus_add`; `corpus_list` lists your
writing and `wingman opportunities list` lists assessed roles. Native Claude.ai/Desktop
attachment forwarding is unverified; corpus/transcript imports remain hosted gaps
for clients without a byte encoder. See
[hosted file imports](docs/MCP-FILE-IMPORTS.md) for client requirements and limits.

**Transcript sources.** `wingman transcripts sources add|list|update|remove|test`
(MCP: `transcript_sources`) records where your call transcripts come from. So far
only a `file_drop` folder can be dry-run; nothing is fetched or filed yet. See
[the design](docs/TRANSCRIPT-SOURCES-DESIGN.md).

`wingman-mcp` exposes the workspace as MCP tools running the same
deterministic validation as the CLI (RFC-008) — stdio for Claude Code and
Claude Desktop on your machine, and an opt-in loopback HTTP transport with
a rotatable capability path for claude.ai web/mobile through a tunnel you
run yourself (RFC-017). A shared service can additionally accept externally
issued OAuth bearer tokens for operator-approved identities (RFC-081);
public signup is not supported. Setup for the local and capability paths:
[docs/INSTALL.md](docs/INSTALL.md) §4.

```bash
claude mcp add wingman -- wingman-mcp    # Claude Code, one line
```

**Interview loops (pilot).** Goals & Friction 0.3.0 helps you name what matters,
what gets in the way, and one next step. Values 0.1.0 is the way in to the
existing people and organisations interview behind `my_values`. `loop_list`, `loop_start`, and
`loop_answer` (CLI: `wingman loop`) serve one card at a time with confirmed
local captures and resume. It runs alongside existing interviews; see
[docs/INTERVIEW-LOOPS.md](docs/INTERVIEW-LOOPS.md).

## Repository Guide

- [`docs/WALKTHROUGH.md`](docs/WALKTHROUGH.md): introduction and guided first session
- [`docs/WALKTHROUGH-HOSTED.md`](docs/WALKTHROUGH-HOSTED.md): for someone whose Wingman is hosted by
  somebody else — two links, no install, no terminal
- [`docs/INSTALL.md`](docs/INSTALL.md): install & operations
- [`docs/SETUP.md`](docs/SETUP.md): graceful-degradation ladder — what works with what you have
- [`VISION.md`](VISION.md): why Wingman exists and the Product Invariants
- [Experience charter](docs/product/EXPERIENCE-CHARTER.md) for the current job search and how Wingman should support people
- [`ROADMAP.md`](ROADMAP.md): phased delivery plan and current status
- [`AGENTS.md`](AGENTS.md): engineering and agent instructions
- [`docs/DESIGN.md`](docs/DESIGN.md): architecture — what the system is
- [`docs/RFC.md`](docs/RFC.md): the decision ledger — why it is this way
- [`docs/EVALUATION.md`](docs/EVALUATION.md): how we measure that it's getting better
- [`docs/RESEARCH-BRIEFING.md`](docs/RESEARCH-BRIEFING.md): competitive-landscape research brief
- [`docs/OSS-REVIEW.md`](docs/OSS-REVIEW.md): whole-repository code review with an open-weight model

## Quick Start (development checkout)

```bash
uv sync
export WINGMAN_DATA_DIR=./data   # keep workspace data inside the repo checkout
uv run wingman --help
uv run pytest && uv run ruff check . && uv run ruff format --check . && uv run mypy src
```

## Design Principles

The binding list is the Product Invariants in
[`VISION.md`](VISION.md#product-invariants).

## License

MIT — see [`LICENSE`](LICENSE).
