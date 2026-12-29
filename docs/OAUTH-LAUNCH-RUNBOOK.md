# Invite-only OAuth launch runbook

This is the operator checklist for moving the hosted shared service from
permanent capability URLs to invite-only OAuth. It is intentionally not a
public-signup guide. A Google account signing into Wingman is an application
user; it does **not** need access to the operator's WorkOS dashboard.

The launch is additive for existing tenants and OAuth-only for new invitees:

- existing capability tenants keep working during the migration window;
- an existing tenant may also receive an OAuth identity binding to the same
  workspace;
- a new invitee receives an isolated, unprivileged workspace (unfunded unless
  the operator chose `--funded` on their email invite) and no
  `mcp-http-token` file or permanent `/mcp/{token}` URL;
- login never grants a tenant by itself. An invite or explicit operator
  approval is the trust decision.

## 1. Inputs and secret boundary

Record the non-secret deployment values in the operator's change record:

- public MCP resource URL;
- WorkOS issuer;
- WorkOS JWKS URL;
- Google connection enabled for the WorkOS environment;
- identity-map path;
- shared-service registry path and system account;
- the exact release commit being deployed.

Keep the WorkOS client secret and provider keys only in the approved service
credential store. Never put them in this document, a command-line flag, a Git
issue, an identity map, or a tenant registry. The identity map contains stable
issuer/subject bindings, not email addresses or bearer tokens.

## 2. Pre-deploy gates

Before changing the live service:

1. Confirm CI is green for the exact release commit.
2. Back up the tenant registry, identity map, and every affected workspace.
3. Confirm the previous build is still serving. If installation fails, report
   **stale but serving** rather than **down**.
4. Confirm all four shared OAuth settings are present together:
   `WINGMAN_SHARED_OAUTH_ISSUER`, `WINGMAN_SHARED_OAUTH_AUDIENCE`,
   `WINGMAN_SHARED_OAUTH_JWKS_URI`, and
   `WINGMAN_SHARED_OAUTH_IDENTITIES`.
5. Confirm all five browser OAuth settings are present together before running
   the `/login` → `/setup/` canary:
   `WINGMAN_SHARED_OAUTH_WEB_CLIENT_ID`,
   `WINGMAN_SHARED_OAUTH_WEB_CLIENT_SECRET`,
   `WINGMAN_SHARED_OAUTH_WEB_AUTHORIZE_URL`,
   `WINGMAN_SHARED_OAUTH_WEB_TOKEN_URL`, and
   `WINGMAN_SHARED_OAUTH_WEB_REDIRECT_URI`. The client secret belongs in the
   approved service credential store, not the change record.
6. Confirm the identity-map parent is private, writable by the shared-service
   account, and backed up. Permission denial is not a missing path.

Deploy with `scripts/wingman-provision-shared.sh` or the existing shared
redeploy procedure in [SERVER.md](SERVER.md) (`wg redeploy-shared`, or
`wg upgrade-all` to refresh the operator's own CLI first). The shared service
is the only server a hosted box runs: the per-account `wg start`/`stop`/`cycle`
commands are retired (#617). After deployment, read the live
protected-resource metadata and confirm that its `resource` and
`authorization_servers` exactly match the saved configuration.

## Operator shortcuts (#614)

On the shared host, use the repo's `wg` alias:

```bash
wg invite <email> <slug> [--funded]
wg invite --csv invites.csv [--funded]
wg invites
wg revoke <slug>
wg pending
wg bind <REF> <existing-slug>
wg approve <REF> <reserved-new-slug>
```

`REF` is the reference the person received after their verified sign-in.
The wrappers resolve exactly one pending row, show only the last four subject
characters, run `oauth-bind --preflight` across the service's trusted issuers,
and ask `Proceed? [y/N]` before binding or approving. No answer means cancel.
They invoke one admission operation covering every trusted issuer. They do
not change admission policy. The long CLI forms below remain reference forms.

Paths come from `/etc/wingman/oauth-config-path` (default `oauth.env`), its
`--oauth-identities` setting, `/etc/wingman/tenants.toml`, and the shared
account's home (`tenants/` beneath it). `WINGMAN_SHARED_USER`,
`WINGMAN_TENANT_REGISTRY`, and `WINGMAN_SHARED_DATA_ROOT` override host
locations. Config files are read as data, never executed. Commands use the
shared account via `sudo -H -u` (which preserves argument boundaries), while
workspace preparation uses the existing root-run CLI as required by its
root-owned registry. Sudo authenticates visibly before captured command output; later commands use
noninteractive sudo so an expired ticket fails rather than hiding a password
prompt. Unreadable config files are read through the authenticated sudo path.

`wg remove` is deferred by owner decision: there is no existing CLI removal
operation to wrap, and migration retirement is handled separately in #616.

## 3. Existing-tenant migration window

Do not revoke an existing tenant's capability URL merely because OAuth is now
available. Bind the verified WorkOS `(iss, sub)` to the tenant's existing slug
and workspace, reload, then test both authentication paths. Keep the old path
as rollback for at least one normal operating cycle.

An existing tenant is never invited or approved: `oauth-invite` plus
`oauth-approve` would create a second, empty workspace. Have the person sign in
on either surface so `oauth-pending` lists their exact verified identity, then
bind it to the existing slug with **one** command:

```bash
sudo -iu wingman-shared /home/wingman-shared/.local/bin/wingman tenant oauth-bind <existing-slug> \
  --issuer <exact-verified-iss> \
  --subject <exact-verified-sub> \
  --identities /home/wingman-shared/.config/wingman/oauth-identities.toml \
  --registry /etc/wingman/tenants.toml
```

`oauth-bind` binds that subject under `--issuer` **and** under the other
issuer the shared service trusts (#618): one WorkOS user has the same full
`sub` on the browser-session token and the AuthKit MCP token (#582), so the
person is let in on both surfaces without a second sign-in, refusal, or
command. The trusted issuers are read from the service's own OAuth env files
(`/etc/wingman/oauth.env`, or the path in `/etc/wingman/oauth-config-path`,
and `/etc/wingman/oauth-web.env`), never from a flag; `--oauth-config` /
`--oauth-web-config` point at those files on a box that keeps them elsewhere.
The command refuses, binding nothing, if those files cannot be read, if
`--issuer` is not one of the trusted issuers, or if the subject is already
bound to a **different** tenant on either surface. Both bindings are written
in one replacement of the identity map, or neither is. The output lists each
issuer as `bound` or `already bound`; `--preflight` lists what it `would bind`.

`oauth-bind` signals the reload itself and removes the bound identity's pending
rows on both surfaces. Rerunning it is safe: on an exact existing binding it
changes nothing, and on a tenant bound under only one issuer by an earlier
build it adds the other.

After binding, the browser sign-in (`/shared/login`) shows a migrated tenant
**Your workspace**: a summary of their key status, how many documents are
ingested and when, and the latest digest time, with "Update key" and "Add or
replace data" below it. First-run "Set up your workspace" is shown only while
the workspace holds no ingested data, as for a freshly approved invitee. If an
existing workspace has no verified Anthropic key, the summary says that is the
one thing to do and withholds uploads until it is done (#579).

The legacy escape hatch in `wingman-add-tenant.sh` is accepted only for
`scripts/wingman-migrate-tenant.sh` after that script has restored an existing
workspace. On an OAuth-enabled service, an ordinary add-tenant invocation with
no verified OAuth identity now stops before creating anything. This prevents a
missed flag from silently issuing a permanent URL credential to a new person.

Retire an existing capability token only after all of these are true:

- the same tenant reaches the same workspace through OAuth;
- at least one real MCP tool call succeeds;
- the old service or token has not been needed for one operating cycle;
- the operator has recorded a tested rollback path;
- the user has been told that the old URL will stop working.

### Capability retirement checklist (#616)

1. Back up the identity map securely. Bind the person's verified identity to
   their existing slug with one `tenant oauth-bind` (both trusted issuers).
2. Have the person confirm the new connector reaches their existing workspace
   and a real tool call succeeds. A yes/no binding alone does not prove this.
3. Wait one overnight cycle. Run `sudo /home/wingman-shared/.local/bin/wingman tenant migration --identities <map>`
   to inspect binding coverage and coarse last-use dates, without secrets.
4. Run `sudo /home/wingman-shared/.local/bin/wingman tenant retire-url <slug> --identities <map>`, then
   `wingman tenant reload` (SIGHUP). The old MCP/UI URL now gets exactly the
   unknown-token response; OAuth remains enabled. No token is rotated/deleted.
   An SSE stream already open on the old URL stays open until the client
   disconnects, but it only carries messages from the server: every tool call
   is a new request, checked again, so nothing more can run on that URL (#643).
5. Keep the identity-map backup through the next successful cycle, then delete
   it. Roll back with `sudo /home/wingman-shared/.local/bin/wingman tenant retire-url <slug> --undo --identities <map>` and
   reload: the original capability URL works again.

These commands use the same service env files/options as `oauth-bind`.
Retirement refuses missing issuer bindings or a privileged tenant unless
`--force`, which warns loudly. Undo needs only the registry and bypasses both guards. If the identity map is
broken, restore its backup before reload, which validates both files together. Last-use records are best-effort UTC dates stored per
workspace, not an audit trail; `never recorded` is not evidence of no use.
The separate `/admin/<token>/installations` operator credential is unaffected.

## 4. New invitee policy

First decide which path the person is on:

| Person | Path |
|---|---|
| Already has a tenant (a capability URL today) | §3: one `oauth-bind` of their verified identity to their **existing** slug (it covers both surfaces). Never `oauth-invite` or `oauth-approve` them: that creates a second, empty workspace. |
| New to this server, address known | This section, **email invite**: `oauth-invite --email` (or `--from-csv`) with sudo, send the [invitee message](OAUTH-INVITEE-MESSAGE.md). Their first sign-in with that verified address, on either surface, lets them in. Nothing else to do. |
| New to this server, address unknown, or the email invite did not match | This section, **fallback**: `oauth-invite` a slug, they sign in on either surface, `oauth-approve` their verified identity. That one command covers both surfaces. |

Either way, `oauth-bind` and `oauth-approve` remove the identity they bind from
the pending queue on both surfaces (#569, #618), so `oauth-pending` afterwards
lists only people still waiting.

Send the invitee the [invitee message](OAUTH-INVITEE-MESSAGE.md) with the
connector address. It tells them which Google address to use and what to
send you if something goes wrong, which the Claude error itself does not.

**Email invite (the normal path, #585).** Prepare the tenant and bind it to the
address you are sending the invite to:

```bash
sudo /home/wingman-shared/.local/bin/wingman tenant oauth-invite \
  --email <addr> --slug <slug> \
  --identities /home/wingman-shared/.config/wingman/oauth-identities.toml \
  --registry /etc/wingman/tenants.toml \
  --data-root /home/wingman-shared/tenants
```

Or many at once with `--from-csv invites.csv` instead of `--email/--slug`
(header `email,slug`; every row is checked before any is saved, and errors
name lines, not addresses). It needs sudo because it adds the empty,
unprivileged tenant (unfunded unless `--funded`) to the root-owned registry now; nobody can reach
it until a sign-in claims it. The command signals the running service to
reload. The address is stored only as a keyed hash; matching expires after
`--expires-days` (default 30). `oauth-invites` lists them (slug, kind, expiry,
status; never an address). `--email` puts the address in shell history; prefer
the CSV, and delete it afterwards.

**Funding is chosen when you invite (RFC-087).** Add `--funded` (or
`wg invite <email> <slug> --funded`) to pay for the invitee's model use with
the operator's declared keys from their first sign-in. With `--from-csv` it
applies to every row. Without it the tenant is unfunded, as before. The choice
is written to both the registry (`funded = true`) and the invite, and
`oauth-invites` shows `funded=yes`. A sign-in claims a funded tenant only when
its invite says it is funded. So do **not** hand-edit `funded = true` onto a
tenant whose unfunded email invite is still unclaimed: the sign-in is refused.
Either wait until it is claimed, or remove the flag and reload. To fund or
unfund someone after they are in, edit the registry and run `wg reload`. Anyone
who controls the invited address gets the funded workspace, so check the
address before using `--funded`.

When the person signs in, in Claude or in the browser, in either order, with a
Google account whose WorkOS-verified address is that one, they are bound to
the prepared tenant on **both** surfaces and let straight in. The invite is
consumed. The log line is `email invite claimed: ref=XXXX-XXXX slug=<slug>`.

If they sign in with a different address, theirs is unverified, or the invite
expired, they get today's refusal and reference instead; use the fallback
below with the same slug (`oauth-approve` accepts a prepared tenant).
`oauth-invite-revoke <slug>` withdraws an unclaimed invite; its prepared
tenant stays registered but unbound, so remove its registry entry and
directory by hand if you will not reuse the slug.

**Fallback: slug-only invite and manual approval.** Reserve the slug before
sending the connector address:

```bash
sudo -iu wingman-shared /home/wingman-shared/.local/bin/wingman tenant oauth-invite <slug> \
  --identities /home/wingman-shared/.config/wingman/oauth-identities.toml \
  --registry /etc/wingman/tenants.toml
```

With a slug-only invite, the invitee's first verified sign-in remains
forbidden and creates no workspace. It records the opaque issuer/subject pair in the bounded pending
queue. Browser setup and MCP use different WorkOS token classes and issuers,
but one WorkOS user has the same full `sub` under both (#582), so one sign-in
on either surface is enough. If they tried both, `oauth-pending` shows two rows
with the same subject; approving either one covers both. Confirm the identity
out of band. Two rows with **different** subjects are two different WorkOS
users; never link them by inference.

Each refusal shows the person a reference such as `K3QF-7XWD` and asks them to
send it to you; the same `ref=` appears on their row in `oauth-pending`. Match
on it, together with `first_seen`, when they get in touch.
If `WINGMAN_OPERATOR_TODOIST_TOKEN` is configured (see [SERVER.md](SERVER.md)),
you also get a Todoist task carrying that reference the first time they sign in,
so you need not wait for them to get in touch.

Approve the exact verified identity to create the reserved tenant. Like
`oauth-bind`, `oauth-approve` binds the subject under `--issuer` and under the
other issuer the shared service trusts, read from the service's OAuth env
files as data. It runs as root through plain `sudo`, whose environment never
loads those files, so it parses only the issuer settings from them (never
sources them; nothing else in them, including the browser client secret, is
printed). It refuses before creating anything if the files cannot be read,
`--issuer` is not trusted, or the subject already belongs to a different
tenant on the other surface. Its output ends with `Bound under: <issuers>`.

```bash
sudo -iu wingman-shared /home/wingman-shared/.local/bin/wingman tenant oauth-pending \
  --identities /home/wingman-shared/.config/wingman/oauth-identities.toml

sudo /home/wingman-shared/.local/bin/wingman tenant oauth-approve <slug> \
  --issuer <exact-verified-iss> \
  --subject <exact-verified-sub> \
  --identities /home/wingman-shared/.config/wingman/oauth-identities.toml \
  --registry /etc/wingman/tenants.toml \
  --data-root /home/wingman-shared/tenants
```

Do not obtain `sub` from email, a screenshot, or user input; use the verified
pending record from the completed OAuth exchange. (The RFC-081 email-invite
amendment narrows this: the service itself, never an operator, may match an
issuer-verified address to an invite.) The lower-level direct
trusted-user command in [SERVER.md](SERVER.md) remains an operator fallback,
not the normal invite path.

After provisioning, verify deterministically:

```bash
# Replace these with the actual paths for the approved slug.
test -d /home/wingman-shared/tenants/<slug>
test ! -e /home/wingman-shared/tenants/<slug>/mcp-http-token
```

Also confirm that the registry entry is unprivileged and unfunded unless the
operator separately approved those grants. Absence of a model key is expected:
model-free tools work, and model-backed tools must refuse until BYOK setup or an
explicit per-tenant funding decision succeeds.

### Approving from chat (opt-in, #658, RFC-086)

A super user (`super_user = true` on their own registry entry; see
[SERVER.md](SERVER.md)) can reserve an invite and approve the sign-in from the
`tenant_admin` tool instead of a shell. Creating the tenant writes the
root-owned registry, so this needs one small root-owned helper that you install
on purpose. Without it, `tenant_admin approve` still works: it prints the exact
`oauth-approve` command above for you to run.

```bash
# From a checkout the service account cannot write (the copy is what root runs):
sudo scripts/wingman-install-register-helper.sh \
  --service-user wingman-shared \
  --data-root /home/wingman-shared/tenants --dry-run    # shows exactly what it will write
sudo scripts/wingman-install-register-helper.sh \
  --service-user wingman-shared --data-root /home/wingman-shared/tenants
```

It installs `/usr/local/libexec/wingman/register-tenant` (root:root), its
config `/etc/wingman/register-helper.conf`, and **one** sudoers rule,
`wingman-shared ALL=(root) NOPASSWD: /usr/local/libexec/wingman/register-tenant`,
checked with `visudo` before it takes effect. The helper takes a slug and
nothing else. It adds a tenant with no `privileged`, `funded` or `super_user`,
only for a workspace directory the service account already created, and
refuses links, bad slugs and anything already registered differently. Then, in
chat: `tenant_admin` `list`, `reserve` (confirm), `approve` with the person's
reference (preview, then confirm), and ask them to reconnect.

Roll back by removing all three, the sudoers rule first, as the installer's
own header says:

```bash
sudo rm /etc/sudoers.d/wingman-register-tenant
sudo rm /usr/local/libexec/wingman/register-tenant /etc/wingman/register-helper.conf
```

`approve` then falls back to printing the command. Deleting only the sudoers
rule is not enough: the service still finds the helper and its config, so
`approve` calls it and sudo refuses, instead of printing the command. The helper
cannot grant `super_user`, `privileged` or `funded`; those stay hand edits of
the registry, followed by `wg reload`.

## 5. One-person launch canary

Use one real invited Google identity as canary A and a different identity as
canary B. Do not use production tenant data as the test marker.

For canary A:

1. Reserve the invite slug.
2. Attempt both the browser `/login` flow and the MCP connector flow through
   WorkOS.
3. Confirm each verified-but-unapproved identity can see no tenant data.
4. Confirm the browser and MCP attempts produced pending rows with the same
   exact `sub` under the two issuers (#582).
5. Approve one identity into a new unprivileged, unfunded workspace with
   `oauth-approve`; confirm its output lists both issuers under `Bound under:`.
6. Sign in again and confirm both surfaces reach the approved slug.
7. Open the OAuth-protected `/login` → `/setup/` surface, add a BYOK credential, and upload a
   harmless test CV. Confirm the credential never appears in chat, logs, or
   browser URLs.
8. Connect the MCP client and call one read-only status tool.
9. Add a unique, non-sensitive canary record through the normal Wingman tool.
10. Disconnect, sign in again, and confirm the same workspace and record return.

For canary B:

1. Sign in without approval and confirm it sees no data from canary A.
2. If approved into its own workspace, confirm A's canary record is absent.
3. Presenting A's MCP session ID under B's valid credential must be refused.

Finish by confirming that canary A has no `mcp-http-token`, existing capability
tenants still work, the shared process stayed up, and no secret or private CV
content appeared in logs. Record pass/fail and the exact deployment commit.

## 6. Failure and rollback

- **New OAuth path fails, existing path serves:** leave existing capability
  tenants in place, restore the previous OAuth configuration/build, and report
  the service as stale but serving.
- **Shared process is down:** restore the previous unit/build first; do not
  mutate identity bindings while the process state is unknown.
- **Approval or provisioning fails:** preserve any successfully created
  workspace, report whether the registry or identity map changed, and retry
  only after reconciling that state. Never claim nothing changed without
  checking both files.
- **Isolation check fails:** stop the launch. Preserve logs with tokens and
  private content redacted; do not approve another identity.
- **Browser setup fails:** keep the tenant unfunded. Never move a key through
  chat as a workaround.

Public signup, automatic funding, and autonomous external actions remain out
of scope after this canary passes.

## 7. Triage: Claude says "Couldn't reach" or "Couldn't connect"

Claude shows the same generic message for an unreachable host, a failed
discovery, and a successful sign-in that Wingman then refuses with 403
because the identity is not approved yet. The message does not say which.
Work through these in order: each is cheap, and each rules out a whole layer
before the next, more expensive step.

0. **Is the host online upstream?** On the server:

   ```bash
   tailscale netcheck
   tailscale status
   ```

   Expect `UDP: true`, a public IPv4, and a nearest DERP region with a
   latency. An ISP outage looks like the LAN still working (the router
   answers) while DERP, the coordination server and DNS all time out; Funnel
   cannot deliver anything then. Nothing below is meaningful until this is
   healthy.

1. **What does the app's own record say, for the whole day?** Read the shared
   service's journal across the day, not a five-minute window around one
   attempt. A member of `adm` can do this without sudo:

   ```bash
   journalctl _UID=$(id -u wingman-shared) --since today --no-pager -o short-iso --utc \
     | grep -E 'bearer (verified|refused)'
   ```

   `bearer verified but unprovisioned` means OAuth **succeeded**: Claude
   obtained a token and Wingman refused it only because the identity is not
   bound (go to step 2). `bearer refused` means a token arrived but failed
   validation. No bearer lines at all means no Claude token ever reached the
   server. Once request logging is deployed, the `wingman.access` lines show
   every request to the OAuth surface (method, path, status, duration), so
   unauthenticated discovery requests become visible too.

2. **Is the person waiting for approval?**

   ```bash
   sudo -iu wingman-shared /home/wingman-shared/.local/bin/wingman tenant oauth-pending \
     --identities /home/wingman-shared/.config/wingman/oauth-identities.toml
   ```

   A verified identity here receives a 403 that Claude reports as "couldn't
   connect". Approve or bind it (§3/§4). Each row carries `ref=XXXX-XXXX`,
   the same reference that person was shown on the browser page and in the
   403 body. Match a quoted reference to its row. An `ofid_…` code is
   Claude's own support reference and does not identify a row. No WorkOS sign-in window opening is
   **not** evidence that OAuth never ran: WorkOS silently reuses an existing
   session, so a person who signed in through the browser earlier can
   complete the connector's OAuth flow without seeing anything.

3. **Does the public path work from outside the tailnet?** On a machine that
   is on the tailnet, MagicDNS resolves `*.ts.net` to the server's 100.x
   address, so a plain `curl` skips Funnel entirely and proves nothing about
   the public path. Force the public address:

   ```bash
   host=<server>.<tailnet>.ts.net
   for ip in $(dig +short "$host" @1.1.1.1); do
     curl -sS -o /dev/null -D - --resolve "$host:443:$ip" -X POST \
       -H 'Content-Type: application/json' -d '{}' "https://$host/shared/mcp" \
       | grep -iE '^(HTTP|www-authenticate)'
   done
   ```

   Expect `401` and a `WWW-Authenticate: Bearer resource_metadata="…"`
   header, quickly. Fetch that metadata URL the same way and check that its
   `resource` exactly equals the connector URL.

4. **Only then reproduce it live.** Start a follower, note the UTC time, and
   reconnect once:

   ```bash
   journalctl _UID=$(id -u wingman-shared) -f -o short-iso --utc
   ```

Red herring: bursts of `TLS handshake error` lines in the `tailscaled`
journal (SSLv3/TLS 1.0 version probes, ALPN lists like `"http/0.9" "spdy/1"
"h2c" "hq"`, odd cipher lists) are internet TLS scanners reaching the Funnel
address, not Claude or an invitee.
