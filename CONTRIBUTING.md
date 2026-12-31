# Contributing

Thanks for your interest in Wingman.

## How contributions are accepted

Contributions from anyone are welcome: issues, fixes, documentation and
ideas. Every change is merged only after the maintainer, [@dhk](https://github.com/dhk),
reviews and approves it. Opening a pull request is an offer, not a guarantee
that it will be merged; a change may be declined or reshaped to fit the
project's direction.

## Proposing a change

1. For anything beyond a small fix, open an issue first describing the
   problem and the change you have in mind.
2. Make one focused change on a branch and open a pull request that links
   the issue.
3. Say what you changed, why, and how you checked it.

Read the [README](README.md) first; it describes what the project does today
and what is still planned.

## Checks before a pull request

The commands are in the README's
[development checkout](README.md#development-checkout) section. The default
test run makes no live model, embedding, search or external-write calls.

## Where the rules live

This file says how a contribution is accepted. It doesn't restate the
engineering rules, which are authoritative elsewhere:

- [`AGENTS.md`](AGENTS.md): working method and invariants for anyone, person
  or agent, changing the code.
- [`VISION.md`](VISION.md#product-invariants): the Product Invariants a change
  must not break.
- [`docs/RFC.md`](docs/RFC.md) (indexed in [`docs/RFC-INDEX.md`](docs/RFC-INDEX.md)):
  decisions already made. A change that reverses one adds an entry.
- [`docs/SURFACE-PARITY.md`](docs/SURFACE-PARITY.md): every new CLI command or
  MCP tool needs a row; a test enforces it.

## Security

Do not put credentials, personal data or exploit details in a public issue
or pull request. See [`SECURITY.md`](SECURITY.md#reporting-a-problem).
