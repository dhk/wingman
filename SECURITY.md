# Security

This page says what leaves your machine, who controls a hosted workspace,
and how to report a problem. It points to the decision records (RFCs) and
operating guides that are authoritative; where this page and one of them
disagree, the linked document wins and this page has a bug.

## Reporting a problem

Please don't put credentials, personal data or exploit details in a public
issue or pull request. Open a short public issue asking for a private
channel, without the details, or use GitHub's private vulnerability
reporting on this repository if it is enabled. The maintainer is
[@dhk](https://github.com/dhk). There is no bug bounty.

## What leaves your machine

Wingman is local-first, not local-only. The workspace (one SQLite file, an
inbox and a reports folder) stays where it is; the features below send
something out, and each runs only when you invoke it or schedule it.
"Local alternative" means a way to get the feature, or a weaker version of
it, with nothing sent.

| Feature | What is sent | Destination | Started by | Local alternative | Authority |
|---|---|---|---|---|---|
| Profile and document extraction (`ingest`, `assess`, transcript claims) | The document's text and the extraction prompt | OpenRouter, which routes to the model named in `models.toml` | The command or MCP tool you run | `provider = "recorded"` replays a stored response (tests, demos); otherwise none | [RFC-004](docs/RFC.md#rfc-004-model-routing-through-capability-classes), [RFC-088](docs/RFC.md#rfc-088-all-llm-access-through-openrouter-one-provisioned-key-per-user-669--durable-decision) |
| Synthesis and reasoning (POV cards, themes, fit judgements, briefs, values) | Quoted evidence from your workspace and the prompt | OpenRouter | The command or tool; `overnight` for what you follow | None; deterministic views (dossiers, lists, search) need no model | [RFC-004](docs/RFC.md#rfc-004-model-routing-through-capability-classes), [RFC-016](docs/RFC.md#rfc-016-model-synthesized-company-themes-resolves-an-rfc-012-deferral) |
| Open-web research (person and company deep-dive) | The person's or company's name and the research prompt | OpenRouter's web-search plugin, which queries the open web | Only an explicit deep-dive request, previewed and confirmed before a paid run | None | [RFC-059](docs/RFC.md#rfc-059-the-company-deep-dive--same-provider-as-the-person-deep-dive-two-source-gates-instead-of-none-issue-350) |
| Semantic search and similarity (`embed`, `search`, `people similar`) | The text being embedded, including a search query | Voyage AI when `embed_semantic` is `voyage` | `embed`, `sync`, `search`, similarity commands | `provider = "hashed"`: keyword-level, nothing leaves | [RFC-010](docs/RFC.md#rfc-010-semantic-similarity-via-embeddings-stored-in-sqlite), [RFC-022](docs/RFC.md#rfc-022-unified-search-across-every-store-keyword-plus-semantic) |
| News snapshots | The person's name and company, as a search query | Google News RSS | `people news`, `make-it-so`, `overnight` | Skip news; nothing else depends on it | [RFC-014](docs/RFC.md#rfc-014-recent-news-snapshots-via-a-public-news-rss-endpoint) |
| Feeds, approved pages and postings | An ordinary HTTPS GET; no workspace data | The site you named (a feed, a careers page, a posting URL) | `people fetch`, `company research`, `assess --url`, `overnight` | Paste or drop the text into a file instead | [RFC-009](docs/RFC.md#rfc-009-read-only-public-feed-fetching-explicitly-invoked), [RFC-015](docs/RFC.md#rfc-015-company-research-over-user-approved-sources-phase-3-slice-iii), [RFC-024](docs/RFC.md#rfc-024-from-hiring-signal-to-application--posting-fetch-and-the-application-pack) |
| Transcript sources (Wispr Flow) | Your Wispr sign-in, used to list recordings and fetch the ones you release | Wispr Flow | Connecting on the setup page, then releasing a recording | Drop the transcript file in yourself (`ingest-transcript`) | [RFC-094](docs/RFC.md#rfc-094-transcript-sources-configured-on-the-server-and-fetched-by-the-client--durable-decision) |
| Feature requests | The issue title and body you approved in the preview | GitHub, the repository configured with `wingman feature repo` | `feature request`, only after you confirm the preview | None | [RFC-025](docs/RFC.md#rfc-025-feature-requests--the-first-gated-external-write) |
| Backups and digests to Drive | A finished backup tarball (it includes private contact details you imported) or a finished digest | Your Google Drive, after device-code sign-in | `backup`, `overnight`, once Drive is authorised | `backup --no-drive` (MCP `drive=False`) keeps a backup local | [RFC-053](docs/RFC.md#rfc-053-google-drive-push-for-backups--digests--device-code-oauth-closed-files-only) |
| Local stdio MCP (Claude Code, Claude Desktop) | Tool results go to the Claude client on your machine, which sends the conversation to Anthropic under that client's own terms | Your Claude client | Every tool call you or the model make | Use the CLI | [RFC-008](docs/RFC.md#rfc-008-a-local-mcp-server-as-the-second-presentation-surface) |
| Loopback HTTP MCP behind your tunnel (claude.ai) | Tool results, over the tunnel you run, to claude.ai | claude.ai through your tunnel | Opting in to the HTTP transport | Stdio MCP or the CLI | [RFC-017](docs/RFC.md#rfc-017-remote-mcp--a-local-http-listener-behind-a-user-managed-tunnel) |
| Hosted use | Everything you give Wingman is stored on the operator's server; tool results go to your Claude client | The operator's server, then your Claude client | Signing in with an invite | Run it yourself ([`docs/WALKTHROUGH-DESKTOP.md`](docs/WALKTHROUGH-DESKTOP.md)) | [RFC-048](docs/RFC.md#rfc-048-one-shared-multi-tenant-process--share-nothing-data-capability-tokens-per-tenant), [RFC-081](docs/RFC.md#rfc-081-invite-only-oauth-for-the-shared-service--verified-identity-selects-an-isolated-tenant) |
| Telemetry | Nothing. The journal is opt-in and written locally | None | `telemetry on` | It is the local alternative | [RFC-023](docs/RFC.md#rfc-023-opt-in-local-usage-telemetry-with-transcript-harvesting) |
| Reports and exports | Nothing. Files are written to the reports folder | None | `export`, `pack`, `overnight` | n/a | [RFC-061](docs/RFC.md#rfc-061-wingman-records-where-an-artifact-was-published-it-never-publishes-one) |

Wingman never sends a message, an application or a post on your behalf
([RFC-006](docs/RFC.md#rfc-006-human-approval-gates-for-all-external-actions)).
The `wingman demo` tour fetches public feeds into a scratch workspace and
needs no keys.

## Keys

API keys live in the macOS Keychain, or on a Linux host in
`~/.config/wingman/secrets.env` (mode 600), and are read at startup; they are
never written to config files
([RFC-019](docs/RFC.md#rfc-019-api-keys-in-the-macos-keychain-hydrated-at-startup),
[RFC-046](docs/RFC.md#rfc-046-split-canonical-host-config--wingmanenv-settings-and-secretsenv-secrets)).
A workspace with no key of its own fails with a message naming the fix
rather than borrowing another workspace's key
([RFC-048](docs/RFC.md#rfc-048-one-shared-multi-tenant-process--share-nothing-data-capability-tokens-per-tenant),
[RFC-080](docs/RFC.md#rfc-080-the-key-ladder-has-two-axes--an-operator-funded-tenant-and-a-refusal-that-names-the-remedy-it-has-issue-514)).

## Hosted use: what the operator controls

On a hosted Wingman, someone else runs the server. Before you put your
career history in it, know that:

- **The operator controls the workspace.** Your data is a separate workspace
  on their server, isolated from other people's by the service
  ([RFC-048](docs/RFC.md#rfc-048-one-shared-multi-tenant-process--share-nothing-data-capability-tokens-per-tenant)),
  but anyone with administrator access to that server can read its files.
- **The operator holds backups and logs.** Backups are the operator's to
  run ([`docs/WALKTHROUGH-HOSTED.md`](docs/WALKTHROUGH-HOSTED.md)); service
  logs are on their server.
- **Model credentials.** If the operator funds your use, they mint an
  OpenRouter key for you with a spending limit and store it in your
  workspace; if you bring your own key, you add it on your sign-in page and
  it is stored in your workspace on their server. Voyage embeddings use the
  operator's shared key
  ([RFC-087](docs/RFC.md#rfc-087-funding-is-chosen-when-an-email-invite-is-made--durable-decision),
  [RFC-088](docs/RFC.md#rfc-088-all-llm-access-through-openrouter-one-provisioned-key-per-user-669--durable-decision)).
- **Access.** You sign in with the account the operator invited; there is
  no Wingman password and no public signup
  ([RFC-081](docs/RFC.md#rfc-081-invite-only-oauth-for-the-shared-service--verified-identity-selects-an-isolated-tenant)).
  The operator can withdraw an unclaimed invite. Removing an admitted
  person's access is an operator action on the server; ask the operator how
  they do it.
- **Connected sign-ins.** A Wispr Flow sign-in is stored in your workspace
  (mode 600, not in backups); whoever can read the service's files can read
  it ([`docs/SERVER.md`](docs/SERVER.md#connecting-wispr-flow-rfc-094)).

Questions worth asking your operator: who else can log in to the server,
how often backups run and where they go, how long logs are kept, whether
they fund your model use or expect your own key, and how you would leave
and take your data with you.

The operator's side of all this is
[`docs/SERVER.md`](docs/SERVER.md#9-shared-multi-tenant-deployment-rfc-048-oauth-amendment-rfc-081)
and [`docs/OAUTH-LAUNCH-RUNBOOK.md`](docs/OAUTH-LAUNCH-RUNBOOK.md).
