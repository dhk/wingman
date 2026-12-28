# Wingman — Getting Started

Someone is running Wingman for you. You install nothing, and there is no
terminal anywhere in this document.

Wingman helps you find a small number of genuinely good roles — and be the
obvious candidate for them — instead of applying to more things.

> Job searching asks a lot of you, so Wingman carries the context and the
> friction. Start with whatever you have — a résumé, LinkedIn, a role you're
> eyeing, or just dissatisfaction with where you are. We'll suggest the next
> step, respect your time and the emotional burden, and show our evidence:
> your words stay yours, inference is labeled and correctable, and gaps stay
> gaps until we develop them together. Every session ends with what you've
> earned and where you'll resume.

Its working rule is that **everything it tells you is traceable**. Every
claim in your profile, every point in a briefing, carries a real sentence
from a real document behind it, or it doesn't get stored. And it **never
sends anything for you** — it drafts raw material you turn into your own
words and send yourself.

## The whole system in one picture

```mermaid
flowchart LR
    subgraph bring["What you bring"]
        dissatisfaction["Dissatisfaction"]
        resume["Résumé / LinkedIn"]
        role["A role or company"]
        people["People you admire"]
        minutes["Five spare minutes"]
    end

    subgraph record["Your record — Wingman builds this with you"]
        values["1 · Who you are<br/>and what you value"]
        evidence["2 · Evidence<br/>of your work"]
        aim["3 · What you're<br/>aiming at"]
    end

    subgraph decide["What it helps you decide"]
        fit["Is this role or company<br/>right for me?"]
        lead["What evidence<br/>do I lead with?"]
        next["What do I<br/>develop next?"]
        talk["Who should<br/>I talk to?"]
    end

    bring --> record
    record --> decide
    decide -.->|"Every session adds one piece,<br/>ends with what you earned,<br/>and resumes exactly there"| record
```

You never build all three layers at once. Each session builds the one layer
today's goal needs:

1. **Who you are and what you value** — short guided interviews about people
   and organisations you'd be glad, or horrified, to be named alongside, and
   why, in your words. Wingman reads back what it hears; your corrected
   wording is what gets kept.
2. **Evidence of your work** — your résumé, LinkedIn, writing, and
   recommendations, in whatever form you have them. Every claim traces to a
   line somebody actually wrote. No invented bullets, and no fit score
   without a real target role.
3. **What you're aiming at** — job criteria in five areas: hard filters,
   role families, strong attractors, anti-signals, and your tie-breaker when
   two good things compete. Wingman drafts from your record with citations;
   you correct it. Only wording you confirm is saved.

## Connect Claude

Your host will have invited **one email address** and sent you two web
addresses:

| | |
|---|---|
| **Connector address** | ends in `/mcp` — this is what you give Claude |
| **Sign-in page** | ends in `/login` — open it in a browser |

Neither address is secret. What opens your workspace is signing in with the
invited account, so look after that account. Signing in with a different one
does not match your invitation.

**In the Claude desktop app or on claude.ai:** Settings → Connectors → Add
custom connector. Name it `Wingman`, paste the connector address, choose
**Connect**, and sign in with the invited account. If you are already signed
in you may not see a sign-in window; that's fine. There's nothing to install.

If Claude says **"Couldn't connect"**, first check which account you signed
in with. Claude shows that message for several different problems. Open the
sign-in page: if it shows a reference like `ABCD-EFGH`, send it to your host
with roughly when you tried, then choose **Reconnect** once they've replied.

Start a new chat and say:

> what do you know about me?

If it answers — even with "nothing yet" — you're connected. Then, before you
put anything real into it, confirm the workspace is yours:

> is this my own workspace, and whose is it?

Expect your own name back — not someone else's. On a server shared with other
people this is the one thing worth checking by hand. If it names anyone
else, stop and tell your host.

## Your first conversation

Wingman opens by asking three things: what you want to achieve today, what
brought you here, and how much time you have — plus whether you'd like to
drive or have Wingman drive. Answer in your own words; there is no form to
get right.

Before you share anything substantive, it will also say plainly how hosting
works: other users can't see your workspace; your host can access the
underlying record to run and support the service and won't share it or use
it outside Wingman without your permission; and relevant excerpts go to the
AI provider when a model does work. That's the honest shape of a hosted
pilot — no promise of absolute confidentiality.

Then it suggests a starting door, with a reason and a time cost. The
suggestion is never a gate. Pick the card that sounds like you:

### "I have five minutes and no energy"

Start the Values interview and pause at your time boundary. Wingman owns the
clock and stops at a natural break. You leave with the first names and
reasons saved, a readout of what you earned, and the exact step you'll
resume at. Nothing to redo.

### "I'm unhappy where I am, but I don't have a target role"

Values first — recommended, not required. About 12–15 minutes with the
readout; it will not be sold to you as five. You name three people you'd be
delighted to have dinner with and three you'd be horrified to be associated
with, then explain why, in your words. Wingman reads back what it hears
resonating in each answer; your corrected wording becomes the value
statement. You leave knowing which companies and people would actually fit
you — résumé and criteria come after, informed by this.

> help me build my profile

### "Here's my résumé / LinkedIn — it's not great"

Bring it as it is; being unhappy with it is useful information, not a
problem. Sign in on the web page and upload whichever you have:

- **Your CV or résumé** — PDF, Word, Markdown, plain text
- **Your LinkedIn profile as a PDF** — on your profile, *More → Save to PDF*
- **Your LinkedIn data export**, if you want your connections too —
  Settings → Get a copy of your data. It arrives by email, usually within
  ten minutes.

If your host is not paying for model use, add your OpenRouter key on the
sign-in page first; uploads are accepted once it is verified. If your host
is covering model costs, there are no keys for you to manage.

Then ask:

> what do you know about me now?

You should see your roles, what you've done, and the skills it found — each
traceable to a line in what you uploaded — plus an honest read on what's
strong, what's missing or stale, and one gap worth developing next.
Coaching, not a verdict. **If something looks wrong, say so.** "That job
title is wrong", "I never worked there", "drop that one" — it will fix it,
and the correction sticks.

### "I have a role or company in mind"

Paste the posting or name the company and ask *"does this fit me?"* or
*"give me Acme's dossier."* You get what matches, what doesn't, and what's
unknown — each point cited — plus the next check that would resolve the
unknowns. Candidates to investigate are never dressed up as claimed fits or
invented openings.

### "I know roughly what I want. Where should I look?"

Set up job criteria. Wingman drafts role families, strong attractors, and
anti-signals from your record, each line cited for your correction, and asks
your hard filters (location, compensation floor, minimum scope, industries
you won't touch) and tie-breaker fresh:

> let's set up my job criteria

A hard filter only removes a posting on what the posting itself states, and
quotes those words. Against a published pay range, a compensation floor is
checked against the top of the range: a wide band usually means the level is
still open. A filter the posting doesn't clearly settle leaves the opening
visible, with a note, rather than hiding it.

*Your host may instead send you a form with the same questions, if you'd
rather answer them in one sitting than in a conversation.*

Once criteria are confirmed, Wingman asks what you'd like to do next —
choose your own adventure:

- **Investigate companies** (~10 minutes of your time after research) —
  candidates with cited reasons they might fit, unknowns, and disqualifiers.
- **Mission alignment** (~8 minutes) — organisations you'd be proud or
  horrified to be associated with.
- **Admired people** (~5 minutes) — people whose work you admire and
  possible warm paths to them.
- **Done for now** — everything saved; resume exactly there.

### "I'm back"

You get a brief recap of what you earned last time, any step you paused on,
and a check on what you want to achieve today and how long you have. You
are never re-interviewed from scratch.

## Every session ends with a readout

Whether you finish or pause, Wingman closes with what you built, what it
unlocks, and the next step with its time cost — or permission to stop and
resume exactly there. No points, no streaks. Earned means a durable piece
of your record and something it now lets you do, honestly bounded: gaps
stay gaps until you develop them together.

## What comes next

All of these are sentences you type to Claude, not commands to remember.

**Finding work**

- **Assess a role** — *"does this fit me?"* Cited verdict per requirement:
  what matches, what doesn't, what it can't tell.
- **Build an application pack** — *"build me an application pack for this"*
  pulls together the material for a specific role.
- **Save answers you'll reuse** — *"save this answer for reuse"* keeps it,
  with the context, so you're not rewriting it again.
- **Dump leads somewhere** — *"add these to the heap"* catches a burst of
  links instantly; nothing is fetched or spent until you sort them.

**Companies and people**

- **Follow a company** — *"follow Acme at https://acme.com"* watches it, and
  its people, for anything worth knowing.
- **Company intelligence** — *"give me Acme's dossier"*, *"what's Acme's
  point of view?"*, *"what's the latest on Acme?"*
- **Deep-dive a person** — *"do a deep dive on Jane Author."* This reaches
  the open web and costs real money, so it asks before spending and saves
  nothing until you approve what it found.
- **Find a warm introduction** — *"who do I know who could introduce me at
  Acme?"*
- **Give a relationship a goal** — *"what's my goal with Jane?"*, then
  *"log that I had coffee with Jane, we talked about X."* Both become
  evidence for the next conversation.

**Every day**

- **Your digest** — *"show me today's digest, then help me triage it."*
  Something runs overnight for you; triage teaches it what to stop showing
  you.
- **Ask your workspace anything** — *"what do we know about semantic
  layers?"* searches everything at once and cites what it finds.
- **A point-of-view document** — *"build me a POV doc on Jane at Acme"*
  gathers what you know into something you can walk into a conversation
  with.
- **What you value** — *"what do I actually value?"* once you've done the
  Values interview, drawn from your own answers rather than a personality
  test.

## Because someone else is hosting this

Worth being clear about, since it's different from running it yourself:

- **Your workspace is yours alone.** Other people using the same server
  can't see your data, and you can't see theirs. The identity check above
  is how you confirm that for yourself.
- **Your data lives on their machine**, not yours. Your host can access the
  underlying record to run and support the service; they won't share it or
  use it outside Wingman without your permission. Relevant excerpts go to
  the AI provider when a model does work.
- **The overnight run happens for you automatically.** You don't schedule
  anything.
- **Somebody has to pay for the thinking.** If your host is covering model
  costs during the pilot, you don't need API keys and there's nothing to
  manage — if inference ever fails, ask your host rather than hunting for a
  settings page. If your host is not paying, you add your own OpenRouter
  key on the sign-in page; everything that only *reads* what's already
  there keeps working without one, and anything that needs to *think*
  refuses plainly instead of guessing. If a key you just added seems
  ignored, disconnect and reconnect the connector in Claude — an already
  open chat can hold on to what it knew before.
- **Donations are optional and later.** After Wingman has delivered a
  second substantial payoff — criteria confirmed, or a company shortlist
  reviewed — it may ask once whether you'd like to make a one-time $10
  contribution toward model costs via
  [Buy Me a Coffee](https://buymeacoffee.com/davehk). It changes nothing
  about your access, and skipping it is a complete answer.
- **Can't get in?** Ask your host. There is no password for Wingman itself;
  you sign in with the invited account.
- **Backups are theirs to run**, not yours.

If you'd rather run the whole thing yourself, on your own machine and under
your own control, that's what [`WALKTHROUGH-DESKTOP.md`](WALKTHROUGH-DESKTOP.md)
covers — same product, you hold the keys.
