# Co-pilot: revocable, attributed access to another user's workspace

Status: **proposed, not accepted. No code yet.** Issue #678, RFC-095.
Section 5 is the author's review. An independent review of the design
([#678, 2026-12-25](https://github.com/dhk/wingman/issues/678)) found it safe
with named changes, which are written in below. That review did not check the
code, so a source-level review is still outstanding.

## 1. Outcome

An owner lets one named person help with their career workspace. The helper
keeps their own connection. The owner can see what the helper did, and can end
access at once. Nothing the helper types becomes the owner's evidence until the
owner confirms it.

Co-pilot and coach are separate permissions. Neither gives the other.

## 2. Why a workspace switch is not enough

The shared process selects a tenant once per request and binds its `Config`
(RFC-048, RFC-081). Handing a co-pilot the owner's `Config` would do all of
this:

- expose every MCP tool (about 100), including `backup`, `my_urls`,
  `carve_off_persona` and `profile_manage`;
- charge model calls to whatever key that `Config` resolves;
- read and change the owner's persisted active-persona pointer
  (`active-persona.json`);
- record the helper's actions as the owner's own.

So access is checked for each tool call, denied unless listed, and every write
goes to a separate store.

## 3. Design

### 3.1 Identity

Granting and using co-pilot both require an OAuth bearer session. A capability
URL proves possession of a link, not who holds it, so it can do neither. The CLI
and the web UI are out of scope.

The co-pilot creates a single-use **co-pilot code** in their own session and
gives it to the owner. The owner grants by code. The owner never types a tenant
slug, so granting cannot be used to discover which tenants exist. The code has
at least 128 random bits, expires after 24 hours and is stored as a hash. A bad
code gets a generic error, and attempts are limited per caller and overall.
Redemption is reserved atomically and grant creation is idempotent, so one code
makes at most one grant.

A code alone does not show who is receiving access. Before the grant is made,
the owner sees the recipient's verified identity, the scopes, the expiry and
the payer, in a view the server controls rather than the model's retelling,
and approves it explicitly.

### 3.2 Grant

A grant lives in the **owner's** workspace database: co-pilot slug, the verified
identity behind it, scopes, created, expires, revoked, payer. Expiry is
required: 14 days by default, 90 at most. A grant binds both parties by stable
account id and issuer-qualified subject. It never moves to another account
through an email address, a slug or automatic account linking. If the identity
mapping changes, the grant is suspended until the owner consents again.

Scopes are `profile` and `interviews` (the default, read and suggest), then
`relationships`, `opportunities`, `packs` and `documents`, each granted by name.

### 3.3 Entering and leaving

`copilot(action='enter', owner=…)` binds **this MCP session** to the owner's
workspace. `copilot(action='leave')` unbinds it. The binding is held in memory
and is never written to disk. A restart, a new session, a reconnect or a scheduled
run starts in the co-pilot's own workspace. A persisted pointer is rejected: it
would send a later unrelated session's writes to the owner.

The caller and the selected workspace are separate things. Who is calling comes
from the identity verified on that request, never from the session id or from
whatever context the session's task was created with. The binding names a
server-generated session id and its lifetime, the authentication mode, issuer,
subject, the co-pilot's account, the owner's account and the grant id and
version. Any mismatch is refused before a workspace is opened. `enter` and
`leave` are serialized with calls. A request that expects a binding which no
longer holds fails visibly; it never runs silently in the caller's own
workspace.

### 3.4 Enforcement

One check sits in front of tool dispatch. While a session is bound:

1. reload the grant from the owner's database: it exists, is not revoked, has
   not expired, and the identity matches;
2. the tool and its action are in the allowlist for the granted scopes;
3. write the audit row;
4. only then run the tool.

If any step fails, nothing runs. Revocation applies to the next call of an open
session. **A call already running may finish**, including its result and its
write (owner decision, 2026-12-25: co-pilot rests on trust in a person the
owner chose). This is what "immediately" in #678 means. It does not extend to
queued or detached work: a co-pilot call starts none.

Expiry is judged on the server's UTC time, refused when now >= expiry, and
refused when the grant cannot be read or the time cannot be trusted. Neither a
clock set back nor a restored backup may revive an expired or revoked grant.

A tool that is not listed is refused, so a new tool is closed until somebody
adds it. A test enumerates every registered tool and fails when one is in
neither the allowlist nor the denied list. MCP resources and prompts are refused
while bound.

Never available to a co-pilot, under any scope: deleting, merging, export and
persona carve-off, backup, keys, URLs, telemetry, usage, tenant administration,
feature filing, outbound fetches the owner did not ask for, and granting.

The `profile` scope shows profile items with their supporting quotes. It does not
show whole documents or run free search; those need `documents`.

An allowlist of existing tools is not enough, because a general reader, a nested
tool call or a deferred job can return more than was meant or change the owner's
data. So the first slice is a **dedicated read-only profile view** with a fixed
set of fields and a limit on quotes: no source documents, no model calls, no
side effects. The handler receives that reader only. It gets no owner `Config`,
cached storage handle, persona selection or nested dispatch, and workers inherit
no delegation. The web UI, CLI and schedules stay outside co-pilot entirely.
Listing, reading or subscribing to resources, prompts and fetching task results
are refused while bound. Interview reads and suggestion writes stay off until
each existing tool's actions, aliases, defaults and argument variants have been
listed and judged.

While bound, the co-pilot is always in the owner's own scope. The owner's
active-persona pointer is neither read nor changed.

### 3.5 Suggestions, not evidence

A co-pilot's write goes to a new `copilot_suggestions` table: who, when, grant,
kind, text, state. No profile, interview or relationship table gets a row.

The alternative, a flag on existing rows, is rejected. Every reader (assessment,
POV, pack, search, completeness, export) would have to filter on it, and one
missed filter turns a helper's words into the owner's claim.

The owner reviews suggestions in their own session. Confirming one shows the
exact text and files it through the normal capture path, with the co-pilot
recorded as origin. The owner may edit first. Text shown to a model during
review is untrusted data, not instructions.

A model that reads a suggestion could also ask to confirm it, so confirmation is
outside the model's authority. A person approves the final text, its destination
and its author. The approval is single-use, bound to the owner, that revision
and that destination, and an edit voids it. Pending suggestions are excluded
from indexing, embeddings, summaries, exports and general readers, each proven
with a unique synthetic marker.

### 3.6 Audit

An append-only table in the owner's database records each co-pilot call: time,
co-pilot, grant, tool, action, record ids touched, and allowed or refused. It
holds no record content. If the row cannot be written, the call is refused. No
co-pilot tool reads or changes it. The owner reads it with
`copilot(action='log')`.

One row before the call cannot say what happened. Each call records an intent
and then an outcome under one id: actor, owner, scope, record ids, decision,
result and time. The outcome is stored before the result is released, and a
write commits with its audit row. Grants, revocations, refusals and
cancellations are recorded too. Arguments, codes and free text are never logged.
Logging is rate limited, gaps raise an alert, and **revoke works even when the
audit store does not**.

### 3.7 Visible context

Every result in a bound session starts with `co-pilot for <owner> — expires
<date>. Say "leave co-pilot" to return to your workspace.` The wrapper adds it,
so no tool can omit it.

### 3.8 What the owner is told

The grant text says that the co-pilot's assistant may keep what it is shown;
that quotes can name other people; that whoever operates the host with root
access can reach plaintext, backups, service behaviour and the audit log, which
the owner cannot check through the same service; and that paying for model calls
does not control the co-pilot's own client. No paid action is enabled before
each grant has a budget, reserved safely under concurrent calls, with the spend
shown to the owner.

## 4. Proposed answers to the open questions

**Who pays?** Decided 2026-12-23: the owner. The owner's data then stays with the
owner's provider account, the calls show in the owner's usage report, and a
provisioned key's limit (RFC-088) bounds the spend. The grant text says so. A
co-pilot-pays option would send the owner's data through the helper's account
and is not built.

**Move an existing persona into the owner's account?** Decided: not in this design. A
persona may hold the coach's inferences. Moving it is an export and import with
its own consent question. File it separately.

## 5. Security review of the design

| Threat | Control | What remains |
|---|---|---|
| Co-pilot calls a tool outside the scope | Deny-by-default check, enumeration test | A listed tool may return more than its scope. Each needs its own output test. |
| Revoked or expired co-pilot continues | Grant reloaded on every call | A running call finishes. Accepted by the owner, 2026-12-25. |
| Stolen co-pilot session | OAuth only, short expiry, audit | The thief has the co-pilot's access until revoke or expiry. |
| Owner's capability URL is used to grant | Granting requires OAuth | None for granting. Retiring capability URLs (#551) stays worthwhile. |
| Co-pilot grants access onward | No grant tool while bound; grant is taken from the caller's own tenant | None known. |
| Helper text becomes owner evidence | Separate table; owner confirms | An owner may confirm without reading. |
| Injected instructions in owner data or in suggestions | Allowlist limits effect; data is framed as untrusted | The client model can still be misled within the allowlist. |
| Data leaves through the co-pilot's client | None possible | The co-pilot's assistant sees what it is shown and may keep it. The grant text must say this. |
| Session binding reaches the wrong session | Keyed by the tenant-bound session id; caller checked on every request | Shown to hold by the 2026-12-25 experiment, given that check. Identity saved when the session was created is stale (#404), so it is never used. |
| Tool reads a workspace resolved before the check | Bind `Config` through the existing resolver, per call | Audit tools for cached `Config` or storage handles. |
| Third parties named in the owner's data | Relationships are a separate scope | Profile quotes can name people. |
| Operator grants themself | No tool or CLI path | An operator with root can edit the database or the audit log. This design cannot prevent that. |

## 6. Slices

1. Grant, revoke, list, audit and the enforcement check, with the dedicated
   read-only `profile` view and no writes.
2. Interview scope and suggestions, with owner review.
3. Further scopes, one at a time, each with output tests.

Before slice 1: get a source-level review of the authorization boundary and the
tool inventory. The session binding experiment below is done; it is necessary
but not enough.

### Session binding experiment (2026-12-25)

Run against a second copy of the shared server at `678dc47`, on loopback, with
made-up tenants, a test sign-in issuer and real MCP clients. It added test-only
tools holding the binding in memory. The live service and real data were not
used. None of that code is kept.

| Check | Result |
|---|---|
| A tool sees its session id; it is stable and distinct per session | Yes |
| Binding one session leaves the same person's other session alone | Yes |
| Another workspace's sign-in, or none, presenting the session id | Refused by today's server (403, 401) |
| A second sign-in for the same workspace, or its capability URL, presenting the id | **Admitted by today's server**; refused only by the test's own caller check |
| Identity read from the current request | Correct on each call |
| Identity saved when the session was created | **Stale**: it still named the first caller |
| 400 interleaved calls, bound and unbound | No crossed workspace |
| Session id after the client ended it, or after a restart | Refused (404) |

So session binding can be built, with two requirements:

- Today's session guard ties a session to a **workspace**, not a person. The
  co-pilot check must compare the caller on every request.
- Tools are not given the verified identity today. The bearer path must attach
  it to each request; the experiment did this itself. A context variable will
  not do.

Not covered: the 30 minute idle expiry (the binding must be dropped with it),
`enter` and `leave` racing calls, revocation, and tokens from the real
provider.

### Acceptance tests

On an isolated shared process with synthetic owner O, co-pilot H and unrelated
user U, distinct database markers, a fake clock and a fake model provider, with
storage opens, writes, provider calls and audit instrumented. A refused call
must reach no business data and no provider.

- **Isolation.** H opens sessions A and B, then enters O on A only. Interleave
  100 synchronized reads on A, B, O and U: only A sees O's permitted fields and
  the banner, every audit row names the right actor, and persona pointers are
  unchanged. Repeat with warm caches in reverse order.
- **Identity.** Present A with no identity, with U, with another issuer's same
  subject, with a capability URL for H and with an expired bearer: each is
  refused and A is unchanged. Repeat with unknown, ended and reused session ids.
  A restart or reconnect drops the binding.
- **Context.** A worker created before `enter`, and work queued while bound and
  released after `leave`, get no delegated access. Racing `enter`, `leave` and
  reads, including cancellation and handler errors, leaves each request with one
  consistent actor, owner, banner and audit identity.
- **Revocation and expiry.** Revoke while a call is paused: it may finish, and
  the next call is refused. Check one tick before expiry, at expiry and after,
  after a clock rollback, and after a new grant (old bindings stay dead).
- **Surface.** With no, wrong, expired and revoked grants the existing isolation
  suite passes. With a valid grant, every registered action and non-tool surface
  returns only approved fields, writes no owner business data and makes no
  outbound call.
- **Failure.** Two redemptions of one code make one grant. An audit failure
  before or after reading returns nothing. Revoke succeeds under load and during
  an audit outage.
- **Before slice 2.** A mock model that asks to confirm without human approval
  fails, as does replaying an approval after an edit. One valid approval makes
  exactly one attributed record.

## 7. Owner decisions

Decided on 2026-12-23:

1. The owner pays for model calls.
2. Persona migration is left out of this design.
3. Granting and using co-pilot require OAuth. Tenants who connect by link are
   excluded.
4. A grant lasts 14 days by default and 90 days at most.

Decided on 2026-12-25:

5. A call already running when access is revoked may finish.
