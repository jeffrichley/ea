# Open-source assistant and agent-workforce systems

Research for ea ticket #4 (map #1). Gathered 2026-12-02.

**Question.** Which popular open-source projects build a personal executive assistant or a workforce of agents, and what can ea learn from them?

**Method.** I pulled GitHub stars, forks and last-push dates with `gh api` on 2026-12-02. Architecture claims come from each project's README or official docs, linked inline. Praise and complaints come from press and reviews, which are marked as secondary sources. Words like principal, install, agent, Assistant, workforce and session are used as `GLOSSARY.md` defines them.

## TL;DR

- The field splits in two. **Personal assistants**: one gateway process, chat channels, memory files, cron (OpenClaw, Hermes Agent, NanoClaw, nanobot). **Agent-company control planes**: an org chart, tickets, heartbeats and budgets on top of agents you bring (Paperclip, Gas Town, Rowboat). ea is a personal assistant that leads a workforce, so it sits between the two. Nobody covers that middle well for a single principal.
- **Almost every successful project converges on the same core.** It has five parts:
  1. A long-lived host process that owns channels and timers.
  2. Per-agent workspaces with a persona file and an instructions file.
  3. Small curated memory plus searchable session history in SQLite.
  4. A structured task ledger with atomic claim.
  5. Wake-on-work plus cron instead of always-on loops.
- **Subscription constraint (primary source).** Anthropic's Agent SDK docs say third parties may not *offer* claude.ai login in their products without approval. Anthropic's help center (update of 2026-10-07) says that, signed in with your own plan, "the Claude Agent SDK and `claude -p` still draw from your subscription limits." So ea running the principal's own Claude Code login fits. ea shipping a hosted login of its own would not. ([Agent SDK overview](https://code.claude.com/docs/en/agent-sdk/overview), [help center](https://support.claude.com/en/articles/15036540-use-the-claude-agent-sdk-with-your-claude-plan))
- **Claude Code already ships several pieces ea might otherwise build:**
  - subagents
  - agent view (`claude agents`)
  - agent teams (experimental)
  - cross-session messaging
  - channels for pushing Telegram, Discord, iMessage or webhooks into a running session (research preview)
  - session-scoped cron (`/loop`)
  - Remote Control

  ([Run agents in parallel](https://code.claude.com/docs/en/agents.md), [Channels](https://code.claude.com/docs/en/channels.md))
- **Two complaints recur across the field:** security (OpenClaw) and token burn from heartbeats and agent check-ins (Paperclip, OpenClaw).

## Popularity snapshot (GitHub, 2026-12-02)

| Project | Kind | Stars | Forks | Created | Last push | Licence | Runs on Claude Code? |
|---|---|---|---|---|---|---|---|
| [openclaw/openclaw](https://github.com/openclaw/openclaw) | personal assistant | 395.6k | 83.1k | 2025-11 | daily | MIT | Claude CLI as a backend option |
| [NousResearch/hermes-agent](https://github.com/NousResearch/hermes-agent) | personal assistant, self-improving | 267.7k | 61.0k | 2025-07 | daily | MIT | no (any model) |
| [stablyai/orca](https://github.com/stablyai/orca) | agent IDE plus bots | 151.2k | 9.7k | 2026-03 | daily | MIT | yes, BYO subscription |
| [thedotmack/claude-mem](https://github.com/thedotmack/claude-mem) | memory layer | 121.3k | 10.6k | 2025-08 | daily | Apache-2.0 | yes (hooks) |
| [paperclipai/paperclip](https://github.com/paperclipai/paperclip) | agent-company control plane | 118.9k | 19.8k | 2026-03 | daily | MIT | yes (adapter) |
| [ruvnet/ruflo](https://github.com/ruvnet/ruflo) (was claude-flow) | swarm harness | 82.8k | 9.8k | 2025-06 | daily | MIT | yes (MCP plus hooks) |
| [crewAIInc/crewAI](https://github.com/crewAIInc/crewAI) | multi-agent framework | 61.4k | 9.4k | 2023-10 | daily | MIT | no (library) |
| [HKUDS/nanobot](https://github.com/HKUDS/nanobot) | lightweight personal agent | 50.5k | 8.8k | 2026-02 | daily | MIT | no |
| [khoj-ai/khoj](https://github.com/khoj-ai/khoj) | "second brain" assistant | 38.3k | 2.6k | 2021-08 | 2026-08 | AGPL-3.0 | no |
| [nanocoai/nanoclaw](https://github.com/nanocoai/nanoclaw) | personal assistant, containerised | 31.2k | 12.6k | 2026-01 | daily | MIT | yes (Agent SDK by default) |
| [gastownhall/beads](https://github.com/gastownhall/beads) | agent task ledger CLI | 29.3k | 2.0k | 2025-10 | daily | MIT | yes (`bd setup claude`) |
| [slopus/happy](https://github.com/slopus/happy) | mobile/multiplayer client | 24.9k | 2.2k | 2025-07 | daily | MIT | yes, reuses subscription |
| [gastownhall/gastown](https://github.com/gastownhall/gastown) | multi-agent workspace manager | 19.0k | 1.7k | 2025-12 | 2026-11 | MIT | yes (Mayor is a Claude Code session) |
| [rowboatlabs/rowboat](https://github.com/rowboatlabs/rowboat) | agent team in group chat | 18.3k | 1.8k | 2025-01 | daily | Apache-2.0 | brings Claude Code in |
| [mtzanidakis/praktor](https://github.com/mtzanidakis/praktor) | personal assistant on Claude Code | 45 | 9 | 2026-02 | 2026-11 | MIT | yes (Claude Code in Docker) |
| [markfulton/ai-employees](https://github.com/markfulton/ai-employees) | scheduled "employee" kits | 954 | – | 2026-09 | 2026-11 | – | yes (plugin) |

Read star counts with care. Several projects (OpenClaw, Hermes, Orca) grew virally in 2026, and Hermes's open-issue count (54k, PRs included) points to a firehose rather than a curated project. GitHub security advisories published: OpenClaw at least 100 (API page cap), Paperclip 12, NanoClaw 11, Hermes 1.

## Projects in depth

### OpenClaw: the reference personal assistant

- **What it is.** "An open-source AI assistant that runs on your own computer and meets you in the channels you already use," with 20+ channels and native apps for macOS, iOS, Android, Windows and Linux. A foundation stewards it, and models and harnesses are plugins. ([README](https://github.com/openclaw/openclaw))
- **How agents run.**
  - A single long-lived **Gateway** per host owns every messaging surface and listens on a loopback WebSocket. launchd or systemd supervises it.
  - Clients (CLI, TUI, web Control UI, macOS app) and device "nodes" (camera, screen, location) connect over a typed protocol with idempotency keys and device pairing.
  - One `GatewayScheduler` drives all cron and maintenance from a single host timer. Missed ticks coalesce, and periodic jobs wait for their previous run to finish.

  ([Architecture](https://docs.openclaw.ai/concepts/architecture))
- **Agents and delegation.**
  - Each agent has a workspace (`AGENTS.md`, `SOUL.md`, `USER.md`), its own state directory and its own SQLite session store.
  - **Bindings** route `(channel, account, peer)` to an agent, and the most specific match wins.
  - Agent-to-agent sessions are on by default. `subagents.allowAgents` limits which agents a given agent may spawn.
  - The "team" preset has one coordinator that hands bounded work to specialists, who return artifacts without delegating further. The docs call it "prompt guidance, not a scheduler."
  - Role instructions require human approval for external sends, purchases, deletion and the like.

  ([Multi-agent](https://docs.openclaw.ai/concepts/multi-agent))
- **Memory.** "Plain files and one SQLite index," in tiers:
  - instructions (`AGENTS.md`, human-written)
  - curated core (`MEMORY.md`, `USER.md`)
  - episodic (daily notes plus transcripts, retrieved on demand)
  - prospective (standing intents plus cron)
  - review (`DREAMS.md`)

  Background **dreaming** promotes candidates in two gates, a rule-based ranking and then a bounded model merge with structural validation, and falls back to append-only on failure. Every entry carries a provenance class (`owner`, `agent`, `untrusted`, `system`). "Cron, heartbeat, and sub-agent sessions produce no promotable memory." Stance: "The write path is the security boundary." ([Memory architecture](https://docs.openclaw.ai/concepts/memory-architecture))
- **Claude.** Supports reusing the local Claude CLI (`claude -p`-style), described as "sanctioned for this integration," plus setup-token and API key. ([Authentication](https://docs.openclaw.ai/gateway/authentication))
- **Praise.** Reach (every chat app, phone nodes, voice), "really does things," a huge skill ecosystem (ClawHub, 5,400+ curated skills in [awesome-openclaw-skills](https://github.com/VoltAgent/awesome-openclaw-skills)).
- **Complaints (secondary).**
  - Security: The Register called it a security "dumpster fire" ([2026-02-03](https://www.theregister.com/2026/02/03/openclaw_security_problems/)). Hundreds of malicious ClawHub skills were reported ([Tom's Hardware](https://www.tomshardware.com/tech-industry/cyber-security/malicious-moltbot-skill-targets-crypto-users-on-clawhub)). Cisco wrote that security "is an option, but it is not built in" ([Cisco](https://blogs.cisco.com/ai/personal-ai-agents-like-openclaw-are-a-security-nightmare)). Its own README says tools run on the host unless you configure sandboxing.
  - Cost: Kaspersky and users report token use in the millions per day, much of it from timers ([Kaspersky](https://www.kaspersky.com/blog/openclaw-vulnerabilities-exposed/55263/)).
  - Size: nearly half a million lines of code (NanoClaw's framing).
  - Subscription turbulence: Anthropic blocked subscription OAuth in third-party harnesses in April 2026, then restored access ([VentureBeat, 2026-05-13](https://venturebeat.com/ai/anthropic-reinstates-openclaw-and-third-party-agent-usage-on-claude-subscriptions-with-a-catch/)). The announced credit scheme was later paused (help center, above).

### Paperclip: "If OpenClaw is an employee, Paperclip is the company"

- **What it is.** A Node.js server and React UI with embedded Postgres that "orchestrates a team of AI agents to run a business": org chart, goals, tickets, budgets, governance. Bring your own agents (Claude Code, Codex, CLI, HTTP bots such as OpenClaw). "If it can receive a heartbeat, it's hired." ([README](https://github.com/paperclipai/paperclip))
- **How agents run.**
  - A **heartbeat execution** layer: a DB-backed wakeup queue with coalescing, budget checks, workspace resolution, secret injection, skill loading, then adapter invocation.
  - Agents wake for assigned work, follow-up messages or schedules, and timer heartbeats are optional.
  - **Routines** (cron, webhook or API) create a tracked issue on each run and wake the assignee.

  (README)
- **Claude Code adapter.**
  - Runs `claude` through ACP by default, or `claude --print --output-format stream-json` in CLI mode, which needs `dangerouslySkipPermissions` because it is headless.
  - "Stores the Claude Code session id and resumes it on the next heartbeat when the working directory still matches."
  - Skills arrive as a temp directory of symlinks via `--add-dir`.
  - Accepts an API key or a Claude subscription login.

  ([Claude Code adapter](https://docs.paperclip.ing/reference/adapters/claude-code/))
- **Ideas worth noting.**
  - **Atomic task checkout** (single assignee plus execution locks).
  - **Goal ancestry** passed to the agent ("agents see the why").
  - Approval gates with revisioned config and rollback.
  - Per-agent, per-task cost tracking with hard stops.
  - Exportable "company templates" with secrets scrubbed.

  (README)
- **Praise.** Task decomposition and ticket threads; solves "20 Claude Code tabs, lost on reboot." Reviews call decomposition its strongest feature ([fast.io](https://fast.io/resources/paperclip-ai-review-2026/)).
- **Complaints (secondary).** Every heartbeat is an LLM call, so cost grows with the number of agents and check-ins, and runaway loops can burn quota before budgets bite ([eesel](https://www.eesel.ai/blog/paperclip-ai-review), [preuve](https://preuve.ai/blog/paperclip-ai-review)). The "autonomous business" promise oversells. It needs an always-on host. It carries 12 published security advisories.

### Hermes Agent (Nous Research): self-improving single agent

- **What it is.** A TUI plus one gateway for Telegram, Discord, Slack, WhatsApp and Signal; a built-in cron with delivery to any platform; isolated subagents; a learning loop that "creates skills from experience." Any model provider. ([README](https://github.com/NousResearch/hermes-agent))
- **Memory.** Deliberately tiny and bounded, in two files: `MEMORY.md` (2,200 chars) and `USER.md` (1,375 chars).
  - "Memory does not auto-compact: when a write would exceed the limit, the memory tool returns an error," which forces the agent to consolidate.
  - Memory is injected as a **frozen snapshot at session start** to preserve the prompt cache.
  - Optional `write_approval` stages writes for review.
  - Past sessions live in SQLite with FTS5 behind a `session_search` tool that returns raw messages.

  ([Memory](https://hermes-agent.nousresearch.com/docs/user-guide/features/memory))
- **Bot Mode (multi-agent).**
  - Each Bot is a profile with "isolated config, memory, skills, credentials, and chat history," a `SOUL.md` persona and optional model pin.
  - Group chats of 2 to 6 bots run up to three serial rounds per message, and a bot "replies only when it has something new to add."
  - `message_agent` lets bots DM each other. The principal's text is never forwarded verbatim.
  - A hard loop guard defaults to 4 bot-to-bot hops.

  ([Bot Mode](https://hermes-agent.nousresearch.com/docs/user-guide/bot-mode))
- **Praise.** Memory that actually persists, skills that compound, runs on a $5 VPS. **Caveats (my read, not sourced).** The issue tracker is very large and the project churns fast. Skills the agent writes itself can drift without review.

### NanoClaw: small, containerised, on the Claude Agent SDK

- **What it is.** Written as a reaction to OpenClaw's size: "one host process and no microservices of its own". Each agent runs in its own Linux container, by default through "Anthropic's official Claude Agent SDK." ([README](https://github.com/nanocoai/nanoclaw))
- **Architecture.**
  - Per-agent workspace with its own `CLAUDE.md`, memory, one container per session, and only the mounts you allow.
  - A **credential gateway** injects secrets at request time, so "agents never hold the raw API keys."
  - **Scheduled tasks with script gates** "avoid waking it when there is no work."
  - Channels install on demand as `/add-<channel>` skills.
  - Agent templates bundle instructions, MCP tools and skills with no secrets.
  - Customisation happens by having your coding agent edit your fork ("skills over features").
- **Praise.** Understandable, isolation by OS rather than allowlists, macOS, Linux and WSL2 support. **Complaints.** Requires Docker. Its optional account/portal collects some telemetry (disclosed in its README). 11 security advisories.

### Gas Town + Beads (Steve Yegge): structured work state for many Claude Code sessions

- **Gas Town.**
  - The **Mayor** is "a Claude Code instance with full context about your workspace", and you talk to it first.
  - **Polecats** are workers with "persistent identity but ephemeral sessions."
  - **Hooks** (git worktrees) hold work state that survives crashes.
  - A three-tier watchdog: a per-project **Witness** detects stuck agents, the **Deacon** patrols, and **Dogs** do maintenance.
  - Severity-routed **escalation** goes up to a human.
  - A **scheduler** caps concurrent workers to avoid rate-limit exhaustion.
  - **Seance** lets a new session query its predecessor's `.events.jsonl` log.

  ([README](https://github.com/gastownhall/gastown))
- **Beads (`bd`).** "Replaces messy markdown plans with a dependency-aware graph": `bd create`, `bd ready` (claimable work), `bd update --claim`, `bd close`. It is backed by Dolt so it syncs across machines and agents, and `bd setup claude` installs hooks. ([README](https://github.com/gastownhall/beads)) This is the strongest public proof of the map's preference: **structured data through a CLI beats sprawling markdown.**
- **Caveats (my read, not sourced).** A heavy and whimsical vocabulary to learn. Coding-centric. Running 20–30 concurrent agents multiplies usage.

### claude-mem: memory capture by a second agent beside the session

Hooks hand every tool call to a local worker. A second agent writes compressed "observations" to SQLite (FTS5) plus Chroma vectors. Each new session opens with "a compact index of past observations, layered so the agent opens full details only when it needs them" (progressive disclosure). Search runs in three steps: index, timeline, details. ([README](https://github.com/thedotmack/claude-mem)) At 121k stars it is the most popular Claude Code add-on found. The lesson is that memory capture can run **off the principal's session**, so it costs responsiveness nothing.

### Orca, Happy: front ends over the principal's own subscription

- **Orca** (151k): an "agent IDE" whose bots take requests from Slack, Linear or GitHub and run on "your own Claude Code or Codex." It has orchestration (one agent splits work across worker workspaces), remote servers and a mobile app that pings you when an agent needs you. ([README](https://github.com/stablyai/orca))
- **Happy** (25k): an end-to-end encrypted mobile and desktop client that "reuses the subscriptions you already pay for." Sessions follow you to the phone, and sessions are multiplayer. ([README](https://github.com/slopus/happy))

Both show that the winning interface pattern is to keep the real Claude Code session on your machine and put a better, phone-friendly surface on top.

### Smaller Claude-Code-native personal assistants

- **Praktor**: a single Go binary.
  - Telegram routes to named agents running Claude Code in per-agent Docker containers.
  - Per-agent SQLite memory with FTS5 plus vector search; `AGENT.md` and `USER.md` editable by agents or the UI.
  - Cron, interval and one-shot tasks with a `check_command` gate.
  - An AES-256-GCM vault that injects secrets as env or files "never exposed to the LLM".
  - A "Mission Control" web UI, plus backup and restore of volumes.

  ([README](https://github.com/mtzanidakis/praktor)) Low stars, but it is the closest architectural match to ea.
- **ai-employees**: an "AI Employee is a folder of scheduled routines that covers one business role," installed as a Claude Code plugin. ([README](https://github.com/markfulton/ai-employees))
- **Rowboat**: agents (Hermes, OpenClaw, Claude Code) and humans in shared group chats, whiteboards and task lists. Agents may propose new agents, and the human approves them first. ([README](https://github.com/rowboatlabs/rowboat))

### Frameworks (context only)

CrewAI, AutoGen, MetaGPT and Letta (now [letta-code](https://github.com/letta-ai/letta-code)) are libraries for building agents. They are not installable assistants, and they would mean rebuilding what Claude Code already does. Letta's memory-block ideas reach ea through the projects above.

## What Claude Code already provides (don't rebuild)

From Anthropic's docs ([agents](https://code.claude.com/docs/en/agents.md), [channels](https://code.claude.com/docs/en/channels.md)):

- **Subagents**, **agent view** (`claude agents`, research preview), **agent teams** (lead plus teammates, shared task list, messaging; experimental, off by default), **dynamic workflows**, **cross-session messaging** between local sessions.
- **Channels**: an MCP server pushes events (Telegram, Discord, iMessage, webhooks) into an *already-running* session, with sender allowlists and optional permission relay. "Events only arrive while the session is open." Research preview. Pro and Max users can opt in per session with `--channels`.
- **Session-scoped cron** (`/loop`, cron tools), **cloud scheduled tasks**, **Remote Control** from the phone, **hooks**, **plugins**, auto memory.

## Ranked ideas for ea to borrow

1. **A task ledger with atomic claim, driven through a CLI** (Beads, Paperclip). Every delegation becomes a record with an assignee, status, blockers, a parent goal and a run history. Agents use `ready / claim / close`. This directly serves the "JSONL/DB via CLI beats markdown" preference and makes observability nearly free.
2. **Wake-on-work, and gate timers with a cheap script check before waking a model** (NanoClaw script gates, Praktor `check_command`, Paperclip coalesced wakeup queue, OpenClaw's single scheduler with coalescing). This is the fix for the field's top complaint, token burn, and it keeps background load off the principal's session.
3. **One small, supervised host process that owns timers and channels, separate from the session the principal talks to** (the OpenClaw Gateway, NanoClaw's single process). The Assistant's interactive session never runs scheduled work itself. It gets results pushed (Claude Code channels fit) and dispatches background sessions.
4. **Bounded curated memory plus searchable history** (Hermes: hard character caps that force consolidation, a frozen snapshot at session start; OpenClaw: tiers and provenance). Keep a few small per-agent "core" records always loaded and everything else in SQLite/FTS that can be searched on demand. Never let cron or subagent runs write promotable memory unreviewed.
5. **Memory capture off the hot path** (claude-mem's hooks feed a side worker, and OpenClaw's dreaming runs in the background). Consolidation happens out of band, never in the principal's session.
6. **A per-agent identity directory** (persona file, instructions, USER profile, own sessions and own credentials) plus **bindings** that route inbound events to the right agent (OpenClaw, Hermes Bot Mode). This matches the glossary: an agent is an identity bound to its memory, and it may have many sessions.
7. **Secrets kept out of the model** (NanoClaw credential gateway, Praktor vault injected as env or files). Agents reference secrets by name. The host injects them at execution time, scoped per agent.
8. **Delegation guardrails:**
   - specialists return artifacts and don't re-delegate by default (OpenClaw team preset)
   - hop limits (Hermes, 4 hops)
   - human approval for external sends, purchases and deletions (OpenClaw, Paperclip approval gates)
   - per-agent spend or usage caps with a hard stop (Paperclip)
9. **Watchdog and escalation** (Gas Town's Witness and Deacon, severity-routed escalation). A cheap, non-LLM process detects stuck or looping sessions and escalates to the Assistant, then to the principal.
10. **Goal ancestry on every task** (Paperclip). A delegated task carries why it exists, so the agent decides better without the Assistant re-explaining.
11. **Small and forkable over a sprawling platform** (NanoClaw against OpenClaw). Security posture and the principal's trust both scale with code size. Ship extensions as Claude Code plugins and skills rather than a bespoke plugin system, and don't run an unmoderated skill marketplace (the ClawHub lesson).
12. **Phone-first surface over the principal's own local session** (Happy, Orca, Claude Code Remote Control and channels). This gives reach without Discord's clunkiness. Build the look and feel as a thin client, not a new harness.

## Pitfalls observed

- **Timers that call the model unconditionally**: the main cost complaint for OpenClaw and Paperclip.
- **Tools running on the host by default**, plus third-party skills: the main security complaint for OpenClaw.
- **Unbounded or auto-compacting memory**: Hermes's design explicitly avoids it. OpenClaw needed provenance tiers to stop untrusted content becoming "owner" memory.
- **Auth fragility on subscriptions**: Anthropic's third-party rules changed three times in 2026. Driving the official `claude` CLI or Agent SDK under the principal's own login is the path that held throughout. Don't build a login of your own on top of claude.ai.
- **Agent-company theatre**: reviews say Paperclip's "zero-human company" oversells. Value came from ticketing and decomposition, not from org-chart role-play.

## Sources

Primary: the GitHub repos and READMEs linked in the table (fetched 2026-12-02); [OpenClaw docs](https://docs.openclaw.ai) (architecture, multi-agent, memory-architecture, authentication); [Paperclip docs](https://docs.paperclip.ing/reference/adapters/claude-code/); [Hermes docs](https://hermes-agent.nousresearch.com/docs/) (memory, bot-mode); [Claude Code docs](https://code.claude.com/docs/en/agents.md) (agents, channels, Agent SDK overview); [Claude help center 15036540](https://support.claude.com/en/articles/15036540-use-the-claude-agent-sdk-with-your-claude-plan).

Secondary (opinion and reports): The Register, Tom's Hardware, Cisco blog, Kaspersky, VentureBeat, eesel.ai, fast.io and preuve.ai reviews, all linked inline.
