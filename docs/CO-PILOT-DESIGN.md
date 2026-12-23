# Co-pilot: revocable, attributed access to another user's workspace

Status: **proposed, not accepted. No code yet.** Issue #678, RFC-095. The
security review below is the author's review of this design. It does not
replace an independent review.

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
slug, so granting cannot be used to discover which tenants exist. The code
expires after 24 hours and is stored as a hash.

### 3.2 Grant

A grant lives in the **owner's** workspace database: co-pilot slug, the verified
identity behind it, scopes, created, expires, revoked, payer. Expiry is
required: 14 days by default, 90 at most. A grant binds to the verified
identity, so a slug that is later reassigned inherits nothing.

Scopes are `profile` and `interviews` (the default, read and suggest), then
`relationships`, `opportunities`, `packs` and `documents`, each granted by name.

### 3.3 Entering and leaving

`copilot(action='enter', owner=…)` binds **this MCP session** to the owner's
workspace. `copilot(action='leave')` unbinds it. The binding is held in memory
and is never written to disk. A restart, a new session or a scheduled run starts
in the co-pilot's own workspace. A persisted pointer is rejected: it would send
a later unrelated session's writes to the owner.

### 3.4 Enforcement

One check sits in front of tool dispatch. While a session is bound:

1. reload the grant from the owner's database: it exists, is not revoked, has
   not expired, and the identity matches;
2. the tool and its action are in the allowlist for the granted scopes;
3. write the audit row;
4. only then run the tool.

If any step fails, nothing runs. Revocation therefore applies to the next call
of an open session. A call already running completes.

A tool that is not listed is refused, so a new tool is closed until somebody
adds it. A test enumerates every registered tool and fails when one is in
neither the allowlist nor the denied list. MCP resources and prompts are refused
while bound.

Never available to a co-pilot, under any scope: deleting, merging, export and
persona carve-off, backup, keys, URLs, telemetry, usage, tenant administration,
feature filing, outbound fetches the owner did not ask for, and granting.

The `profile` scope shows profile items with their supporting quotes. It does not
show whole documents or run free search; those need `documents`.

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

### 3.6 Audit

An append-only table in the owner's database records each co-pilot call: time,
co-pilot, grant, tool, action, record ids touched, and allowed or refused. It
holds no record content. If the row cannot be written, the call is refused. No
co-pilot tool reads or changes it. The owner reads it with
`copilot(action='log')`.

### 3.7 Visible context

Every result in a bound session starts with `co-pilot for <owner> — expires
<date>. Say "leave co-pilot" to return to your workspace.` The wrapper adds it,
so no tool can omit it.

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
| Revoked or expired co-pilot continues | Grant reloaded on every call | A running call finishes. |
| Stolen co-pilot session | OAuth only, short expiry, audit | The thief has the co-pilot's access until revoke or expiry. |
| Owner's capability URL is used to grant | Granting requires OAuth | None for granting. Retiring capability URLs (#551) stays worthwhile. |
| Co-pilot grants access onward | No grant tool while bound; grant is taken from the caller's own tenant | None known. |
| Helper text becomes owner evidence | Separate table; owner confirms | An owner may confirm without reading. |
| Injected instructions in owner data or in suggestions | Allowlist limits effect; data is framed as untrusted | The client model can still be misled within the allowlist. |
| Data leaves through the co-pilot's client | None possible | The co-pilot's assistant sees what it is shown and may keep it. The grant text must say this. |
| Session binding reaches the wrong session | Keyed by the tenant-bound session id | Must be proven: a session task copies context when created (#404). |
| Tool reads a workspace resolved before the check | Bind `Config` through the existing resolver, per call | Audit tools for cached `Config` or storage handles. |
| Third parties named in the owner's data | Relationships are a separate scope | Profile quotes can name people. |
| Operator grants themself | No tool or CLI path | An operator with root can edit the database. This design cannot prevent that. |

## 6. Slices

1. Grant, revoke, list, audit and the enforcement check, with `profile` read
   only and no writes. Tenant-isolation tests with no grant, an expired grant, a
   revoked grant and a wrong identity.
2. Interview scope and suggestions, with owner review.
3. Further scopes, one at a time, each with output tests.

Before slice 1: prove the session binding on a running shared process, and get
an independent security review.

## 7. Owner decisions

All four were decided on 2026-12-23.

1. The owner pays for model calls.
2. Persona migration is left out of this design.
3. Granting and using co-pilot require OAuth. Tenants who connect by link are
   excluded.
4. A grant lasts 14 days by default and 90 days at most.
