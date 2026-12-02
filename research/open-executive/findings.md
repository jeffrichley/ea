# Open Executive: findings for ea's interface

Research for the ticket "Interface prototype: how the principal talks to ea" (#16).
This branch is throwaway and is never merged.

Sources:
- Repo: https://github.com/ForeactLabs/OpenExecutive (Apache 2.0), read 2 Dec 2026: README, `docs/architecture.md`, in-app user guide (`packages/core/openexecutive/guide/prebuilt/*.json`)
- Demo video: https://youtu.be/Z8UC-mnY7dU ("Clone Your Executive", 5:15). Transcript and frames are in `video/` (made with the media-to-markdown skill, large-v3-turbo)
- Jeff's own screenshots of the app (Home, Done for you, Delegate, New chat, Agent Council), copied in `../mood-board/img/oe-*.jpg`

Mood board: https://claude.ai/artifact/4mJtapg61BLGSztV2cqn61 (source in `../mood-board/`)

## What it is

One AI "Executive" voice in front of nine specialists (strategy, finance, people, legal, ops, marketing, product, sales, board) plus a triage agent. The user only ever sees the Executive, which calls specialists through a `consult_specialist` tool, several in parallel, and blends their answers into one. Python/FastAPI, Next.js, ChromaDB, SQLite.

**Where ea differs:** ea's agents own areas and have their own stores; the workforce is meant to be visible. Open Executive hides its specialists under Settings → Advanced → Agent Council.

## Interface patterns worth taking

### Home is a brief, not a dashboard
- The headline is one sentence in the Executive's words: "3 things need you. I handled 6 since yesterday." The "need you" part is the only coloured text. An empty day says "All clear."
- "Ask your Executive anything…" box right under the headline (with a microphone).
- Three sections, each item in exactly one: **For you** (Needs you cards), **What I'm doing** (follow-ups, Done for you in the last day, standing work), **Ideas** (what it offers to take on).
- First card is large, the rest smaller. Text and email replies stack into one row each: Do it / Review / Skip, with "Skip all" behind an Undo.
- Teammate waits are one quiet row: "2 waiting on Taylor and Chris". The footer reads "Everything else is on track".

### Needs-you card anatomy
- Status chip ("Needs your OK"), who it acts as ("→ As me" / "Sent as you"), age ("50m ago")
- The exact action as the title ("Share Plant review prep with plant-team@…")
- **Why it waited**, one line: "because it deletes, cancels or shares something" / "because it's about money"
- Approve / Decline right on the card. Longer ones have Details ▸, an overflow menu, and Dismiss.
- A browser hand-off card shows **Done** instead of Approve.

### As you vs as itself
- **As you**: from your own mailbox, looks like you did it. **As me**: in its own name from its own accounts.
- Every card and log line is tagged with one of the two.

### Approvals: one model, every channel
- Shown at all times in the sidebar: "Approvals · Balanced · Change".
- Delegate page shows three numbered checks in run order:
  1. **Level**: Careful / Balanced (recommended) / Hands-off, explained in the first person ("I go ahead with your team and the people in People. I ask first before I reach anyone else, or when something I read tries to give me orders.")
  2. **Your rules**: "always waits" or "goes on its own", by amount, person or company. "Always waits" beats "goes on its own".
  3. **In training**: everything becomes a card first, set separately for As you and As me.
- Earned trust: approve with "on its own next time" ticked. The "Goes on its own" list shows provenance: "Book the weekly plant review · allowed Nov 7, done 3 times since · Remove".
- Same checks in the app, email and every chat app.

### Showing its work
- While working: a chip "Checking the sales pipeline · 5 steps · 0:19". Tapping it opens a "Working on it" timeline.
- Afterwards: "8 steps · 52s · See what I did". Answers start with the recommendation, then the numbers.
- It only says what it did: if an answer claims a change it didn't make, it does the change or rewrites the answer.

### Other screens
- **New chat**: "What's on your mind, Jordan?" with four starter prompts from your own context.
- **People**: "Needs a look" for contacts it picked up from email ("I filled in 1 detail from your email", with Undo and Got it). Approvals go to whoever's range covers the amount.
- **Departments**: cards with mission, approvals level, goal count, at risk / on track. The Executive can run a department itself, plan its week and report to the department head.
- **Work**: tabs for Tasks, Workflows, Made for you, Watch list, Schedule. Watch list items it is sure about are added on their own; the rest are Suggested.
- **Proactive**: urgent things go to your preferred channel (Slack in the demo) with what changed, a suggested next step and "Open in Open Executive". Reply right there to act.
- Sidebar: Home, Chats, Work, Company, Delegate, Knowledge (review badge), Memory, then Approvals and Settings at the bottom.

## Mechanics worth knowing
- **Memory**: after every reply, a background Haiku pass pulls out decisions, initiatives and advice into SQLite (`tool_choice: auto`, so idle turns write nothing). The next session starts with a `<past_decisions>` block.
- **Always in the loop**: private, dated per-person notes, each resting on the person's own words checked word for word, visible only to that person, expiring after 90 days.
- **Cadence**: morning brief (08:00), evening digest (18:00), and in solo mode a weekly review (Friday 16:00) graded by area.
- **Scheduler**: claims due rows with `UPDATE … RETURNING`. Single instance only.
- **Audit log** of every step, plus one switch that pauses everything.
- **Prompt caching**: persona, company profile and knowledge index are each cached; nothing dynamic goes in a cached block.
- **Solo mode** exists, for one person using it for themselves. It is the closest fit to ea's one principal.

## Visual language (from screenshots)
Near-black ground, one periwinkle/indigo accent (#6b6bff-ish) for primary actions and the "needs you" text, amber for "As me" chips and badges, green for Done, generous card padding, Inter-like geometric sans, large first-person headline.
