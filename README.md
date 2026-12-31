# Wingman

Wingman is a local-first, AI-assisted career intelligence system. It helps
you build an evidence-backed professional profile, judge opportunities
against what you have actually done, understand the people and companies you
care about, and decide what deserves your attention next.

**What it is not.** It is not an autonomous job-application bot. Models
propose, deterministic code checks every claim against a verbatim quote, and
nothing (no message, application or post) is sent on your behalf: you do
the sending (RFC-006). The full list of what Wingman will and won't do is
the Product Invariants in [`VISION.md`](VISION.md#product-invariants).

```mermaid
flowchart LR
    you["Your material<br/>resume, writing, calls"] --> profile["Evidence-backed profile<br/>every claim quoted"]
    world["People, companies,<br/>postings you choose"] --> intel["Intelligence<br/>POV cards, dossiers, signals"]
    profile --> judge["Fit and gaps<br/>cited, met / partial / gap"]
    intel --> judge
    judge --> next["What to do next<br/>digest and action list"]
    next --> act(["You decide and you send"])
```

## Local-first is not local-only

Your workspace is one SQLite file plus an inbox and a reports folder on your
disk. Nothing uploads it as a whole unless you authorise Google Drive
backups, which then send each backup tarball, private imported contacts
included (`wingman backup --no-drive` keeps a backup local). Several features
also call out by design: model calls go to OpenRouter, semantic search can use Voyage
embeddings, and fetching a feed or a careers page makes a request to that
site. Each of these runs only when you ask for that feature, and most have a
local or offline alternative. [`SECURITY.md`](SECURITY.md#what-leaves-your-machine)
lists every one of them before you enter a key.

```mermaid
flowchart LR
    subgraph machine["Your machine (or your operator's server)"]
        ws[("Workspace<br/>SQLite + files")]
        cli["CLI and MCP server<br/>deterministic validation"]
        cli <--> ws
    end
    client["Claude Code / Desktop<br/>or claude.ai via tunnel"] <-->|MCP| cli
    cli -->|"prompts with your evidence<br/>(model features)"| llm["OpenRouter"]
    cli -->|"text to embed<br/>(voyage only; hashed stays local)"| emb["Voyage AI"]
    cli -->|"GET, when you ask"| web["Feeds, pages you approve,<br/>Google News RSS"]
    cli -.->|"opt-in: backups and digests"| drive["Google Drive"]
```

## Try it, then install it

- **Someone runs Wingman for you?** Install nothing.
  [`docs/WALKTHROUGH-HOSTED.md`](docs/WALKTHROUGH-HOSTED.md) starts from the
  two links they sent you.
- **Run it yourself.** [`docs/WALKTHROUGH.md`](docs/WALKTHROUGH.md) is a
  guided first session; [`docs/INSTALL.md`](docs/INSTALL.md) covers
  requirements, keys, MCP setup, scheduling and backups.

```bash
uv tool install git+https://github.com/dhk/wingman   # installs from the Git source
wingman init && wingman doctor
wingman demo    # guided tour on public data in a scratch workspace; no keys needed
```

That command installs from the GitHub source, not from a package index.
Wingman is not published to PyPI. Versions are Git tags (`v0.6.0` is the
latest), `wingman --version` reports the exact build, and the release notes
are in [`docs/RELEASES.md`](docs/RELEASES.md). There is no curl installer:
`uv` already gives a pinned, isolated, uninstallable tool, and a piped shell
script would add a second trust path without adding anything.

## What a session looks like

- **Profile:** `wingman ingest resume.pdf` turns a resume into cited claims;
  anything the model can't quote verbatim is rejected visibly.
- **Opportunity:** `wingman assess --url <posting>` judges each requirement
  met, partial, gap or unknown, citing only your real profile items, and
  `wingman pack "staff mle"` gathers the application material.
- **People and companies:** `wingman make-it-so "Jane"` fetches what Jane
  publishes, distils her stated views with quotes, and reports each step.
- **Every morning:** `wingman overnight` refreshes everything you follow and
  ends in an action list (what, why, who, evidence); `wingman digest` shows it.
- **From Claude:** `claude mcp add wingman -- wingman-mcp` gives Claude Code
  the same tools, with the same validation.

The full catalogue, with every command and its options, is
[`docs/CAPABILITIES.md`](docs/CAPABILITIES.md).

## Privacy and providers, in short

- Keys live in the macOS Keychain or a mode-600 host file, never in config
  files ([RFC-019](docs/RFC.md#rfc-019-api-keys-in-the-macos-keychain-hydrated-at-startup), RFC-046).
- All language-model use goes through OpenRouter with one key per person
  ([RFC-088](docs/RFC.md)). A recorded provider replays stored responses for
  offline tests.
- Usage telemetry is opt-in and local; nothing is transmitted (RFC-023).
- A hosted service puts your workspace on the operator's server. What the
  operator can see and control is in
  [`SECURITY.md`](SECURITY.md#hosted-use-what-the-operator-controls).

## Documentation map

| Question | Authoritative document |
|---|---|
| What must always be true (product invariants) | [`VISION.md`](VISION.md#product-invariants) |
| How the system is built | [`docs/DESIGN.md`](docs/DESIGN.md) |
| Why it is this way (decisions) | [`docs/RFC.md`](docs/RFC.md), indexed in [`docs/RFC-INDEX.md`](docs/RFC-INDEX.md) |
| What is shipped and what is next | [`ROADMAP.md`](ROADMAP.md), [`docs/RELEASES.md`](docs/RELEASES.md) |
| How quality is measured | [`docs/EVALUATION.md`](docs/EVALUATION.md) |
| Installing and operating | [`docs/INSTALL.md`](docs/INSTALL.md), [`docs/SERVER.md`](docs/SERVER.md) (shared host), [`docs/SETUP.md`](docs/SETUP.md) (what works with what you have) |
| Every capability | [`docs/CAPABILITIES.md`](docs/CAPABILITIES.md), [`docs/SURFACE-PARITY.md`](docs/SURFACE-PARITY.md) (CLI and MCP) |
| Security and data egress | [`SECURITY.md`](SECURITY.md) |
| Contributing, and engineering rules for people and agents | [`CONTRIBUTING.md`](CONTRIBUTING.md), [`AGENTS.md`](AGENTS.md) |

Also: the [experience charter](docs/product/EXPERIENCE-CHARTER.md), the
[manual LinkedIn/Woven refresh](docs/LINKEDIN-WOVEN-MANUAL-SYNC.md), the
[competitive research brief](docs/RESEARCH-BRIEFING.md) and the
[open-weight code review](docs/OSS-REVIEW.md).

## Maturity

Wingman is pre-1.0 software used daily by its maintainer and a small
invited group on one hosted server. Its workspace schema migrates forward
automatically, but there is no compatibility guarantee for commands, MCP
tool signatures or file formats between tags yet. Treat it as a working
tool under active development, not a supported product.

## Development checkout

```bash
uv sync
export WINGMAN_DATA_DIR=./data   # keep workspace data inside the checkout
uv run pytest && uv run ruff check . && uv run ruff format --check . && uv run mypy src
```

The default test run makes no live model, embedding, search, email or
external-write calls.

## Contributing, security, licence

- Contributing: [`CONTRIBUTING.md`](CONTRIBUTING.md).
- Reporting a security problem: [`SECURITY.md`](SECURITY.md#reporting-a-problem).
- Licence: MIT, see [`LICENSE`](LICENSE).
