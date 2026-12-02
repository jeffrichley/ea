# Research: running Claude Code agents concurrently and on a subscription

Ticket: [#7](https://github.com/jeffrichley/ea/issues/7) · Map: [#1](https://github.com/jeffrichley/ea/issues/1) · Read 2026-12-02 against Claude Code v2.1.334 docs.

Question: what are the options and limits for running several **sessions** per **agent**, all sharing one memory folder, while the **Assistant**'s interactive session stays responsive? And can it all run on the **principal**'s Claude subscription?

Each rule below is tagged **[doc]** (stated in an Anthropic primary source, with its URL, all read 2026-12-02) or **[inferred]** (my reading, not stated anywhere). Base URL for Claude Code docs: `https://code.claude.com/docs/en/`.

## TL;DR

1. **Subscription auth works for every local mechanism ea needs**: interactive `claude`, `claude -p`, background sessions, channels, `/loop`, and the Agent SDK (it runs the Claude Code binary). Anthropic's restriction is aimed at *third-party products* offering claude.ai login to *their* users. One principal on their own subscription, using the unmodified binary, is the documented-allowed case.
2. **ea must never touch the principal's Claude credentials.** Let Claude Code own its `/login`. Don't harvest, store or proxy OAuth or `setup-token` tokens in ea's installer or config.
3. **A single session is serial by design.** Timers, channel events and cross-session messages all queue until the current turn ends, and each one costs a full-context turn. This is exactly what bogged down the old system. Anthropic's own advice: "To process independent event streams concurrently, run separate sessions."
4. **So: the Assistant's interactive session should receive almost no machine traffic.** Timers and background work go to *other* sessions of the same agent (`claude -p` workers, or background sessions under the supervisor), which report back with a short cross-session message or a structured record the interactive session reads when it chooses to.
5. **Quota is the real ceiling, not a concurrency cap.** No documented cap on concurrent local sessions. Each one draws the shared 5-hour and weekly Max limits independently ("ten agents in parallel uses quota roughly ten times as fast"). Limits "assume ordinary, individual usage".
6. **No hand-accepted starts.** The old system's wake channel needs `--dangerously-load-development-channels`, which shows a confirmation dialog on every start and is *ignored* under `-p` and the SDK. Supported prompt-free drivers are `claude -p` (optionally `--input-format stream-json`) and Agent SDK streaming input, with permissions pre-decided (section 6).
7. **Other principals:** yes, if each one signs in to their own unmodified Claude Code through Anthropic's flow and ea only invokes that binary, never touching credentials. A distributed SDK app offering claude.ai login is the gray zone (section 6).
8. **Claude Code provides no locking on shared memory.** Two sessions resuming one transcript lose messages, and the Write/Edit tools don't lock across sessions. Shared agent memory should sit behind ea's own CLI over a store with real concurrency (SQLite WAL + busy timeout, or append-only JSONL), not free-form markdown edited by several sessions at once.

## 1. Mechanisms for more than one session per agent

### Headless `claude -p`

- [doc] `-p` runs non-interactively, exits non-zero on failure, and supports `--output-format json|stream-json`. The JSON includes `session_id` and `total_cost_usd`. [headless](https://code.claude.com/docs/en/headless)
- [doc] Without `--bare`, `-p` loads hooks, skills, plugins, MCP, auto memory and CLAUDE.md just as an interactive session would. `--bare` skips all of that **and does not use your subscription login**: "bare mode doesn't use your subscription login … never reads OAuth credentials". Bare mode also ignores `CLAUDE_CODE_OAUTH_TOKEN`. `--bare` "will become the default for `-p` in a future release." [headless](https://code.claude.com/docs/en/headless#start-faster-with-bare-mode), [authentication](https://code.claude.com/docs/en/authentication#generate-a-long-lived-token)
  - [inferred] **This is a trap for ea.** Subscription-backed workers must *not* use `--bare`. Once `--bare` becomes the default, ea will have to opt out explicitly. Pin and test this.
- [doc] `--permission-mode` (`auto`, `dontAsk`, `acceptEdits`), `--allowedTools` and `--permission-prompts none` exist for unattended runs. With `none`, anything that would prompt is denied and the run continues. [headless](https://code.claude.com/docs/en/headless#turn-off-permission-prompts-in-unattended-runs)
- [doc] A `-p` run waits up to 10 minutes of idle time for background work it started (`CLAUDE_CODE_PRINT_BG_WAIT_CEILING_MS`). SIGTERM exits with 143 and leaves the turn unfinished, while SIGINT ends the turn first. [headless](https://code.claude.com/docs/en/headless#background-tasks-at-exit)

### `--continue` / `--resume` / `--fork-session`

- [doc] `--resume <session-id>` continues a specific conversation from any directory on the machine. `--continue` picks the most recent one, and since v2.1.257 it won't open a background session that is still running. [headless](https://code.claude.com/docs/en/headless#continue-conversations)
- [doc] **"If you resume the same session in two terminals or two `claude -p` runs at the same time, both write to one transcript. When you resume that session later, messages from one of them can be missing. To keep both conversations, add `--fork-session` to each."** [sessions](https://code.claude.com/docs/en/sessions)
- [doc] Agent view refuses to open a session already running in another terminal ("Can't open — this session is running in another terminal", v2.1.248). [agent-view](https://code.claude.com/docs/en/agent-view)
  - [inferred] One conversation means one writer at a time. A timer must never `--resume` the Assistant's live conversation. It either runs in its own session, or forks from a seed session with `--fork-session` to inherit context without corrupting the original.

### Background sessions and the supervisor (`claude --bg`, `claude agents`)

- [doc] Research preview. `claude --bg "<prompt>"` starts a session that runs with no terminal attached, under a **supervisor** background service (`claude daemon status`). Each session is its own process. Replies sent to a working session "join the session's message queue instead of interrupting the response". `--bg` can't combine with `-p`. [agent-view](https://code.claude.com/docs/en/agent-view)
- [doc] An idle, unattached session is stopped after about an hour and restarts from disk on the next attach or reply. Pin it (`Ctrl+T`) to keep it warm. Sessions survive sleep but stop on shutdown or reboot. If the supervisor dies, sessions stop unless a new supervisor connects within about a minute. [agent-view](https://code.claude.com/docs/en/agent-view)
- [doc] "The supervisor and its sessions authenticate with the same stored credentials as your interactive sessions." Its Limitations section says: "background sessions consume your subscription usage the same as interactive sessions, so running ten agents in parallel uses quota roughly ten times as fast as running one." [agent-view](https://code.claude.com/docs/en/agent-view#limitations)
  - [inferred] This is the closest thing to a built-in version of the old system's daemon: a process supervisor for Claude Code sessions, owned and maintained by Anthropic. Its research-preview status and fast churn (dozens of behaviour changes since v2.1.139) make it risky as a hard dependency for v1. Treat it as optional.

### Remote Control

- [doc] Subscription only (Pro/Max/Ultra/Team/Enterprise). "API keys are not supported." `setup-token` / `CLAUDE_CODE_OAUTH_TOKEN` "can't establish Remote Control sessions". [remote-control](https://code.claude.com/docs/en/remote-control#requirements), [authentication](https://code.claude.com/docs/en/authentication#generate-a-long-lived-token)
- [doc] Outside server mode there is one remote session per interactive process. `claude remote-control` (server mode) hosts several sessions from one process. `--capacity` sets the most concurrent sessions (default 32), and `--spawn same-dir|worktree|session` chooses the layout. If the connection drops, the server gives up after roughly 10 minutes and exits. [remote-control](https://code.claude.com/docs/en/remote-control)
  - [inferred] Remote Control is a way for the principal to *reach* the Assistant from a phone. It isn't a scheduling or concurrency primitive. It also covers part of the "Discord was for reach" need with no bot to run.

### Channels (push events into a running session)

- [doc] Research preview. A channel is an MCP server that pushes events into an already-open session. It needs claude.ai auth or a Console key. Pro/Max/Ultra users without an org skip the admin gating. Telegram, Discord and iMessage plugins come from the official marketplace. Custom channels need `--dangerously-load-development-channels` during the preview. [channels](https://code.claude.com/docs/en/channels)
- [doc] **"Events queue into the session and are processed in order. If several notifications arrive while Claude is busy, they're delivered together on the next turn … To process independent event streams concurrently, run separate sessions."** [channels-reference](https://code.claude.com/docs/en/channels-reference)
- [doc] Permission relay lets an allowlisted sender approve tool use remotely. "Anyone who can reply through the channel can approve or deny tool use in your session." [channels](https://code.claude.com/docs/en/channels#security)
  - [inferred] The old system's wake relay was a home-grown version of this. Channels are now first-party, but they deliver into *one* session, so they carry the same serialisation problem (see section 4).

### Cross-session messaging (`ListAgents` / `SendMessage`)

- [doc] Same-machine sessions can message each other over a per-session Unix socket (macOS, Linux, WSL 2), never through Anthropic. A `-p` session binds an inbox too. `--bare` does not. "The receiving Claude reads the message between tool calls during an active turn. When the receiving session is idle, Claude Code starts a new turn." [cross-session-messaging](https://code.claude.com/docs/en/cross-session-messaging)
- [doc] `notify_when_idle` sends a single notice when another session next goes idle. Subscribing "without starting a turn or spending tokens in the watched session". [cross-session-messaging](https://code.claude.com/docs/en/cross-session-messaging#get-a-notice-when-another-session-goes-idle)
- [doc] Hooks and Bash get `CLAUDE_CODE_MESSAGING_SOCKET` / `CLAUDE_CODE_MESSAGING_TOKEN`, so a script can post into its own session. Inbound handling is controlled by `crossSessionInbound: accept|hold|refuse`. A `-p` worker needs `accept` set in `--settings` to take messages unattended. Limits: at most 50 queued accepted messages, about 1M characters per message, burst and loop throttling. [cross-session-messaging](https://code.claude.com/docs/en/cross-session-messaging#the-sessions-inbox-socket)
- [doc] "Each delivered message counts toward usage like a prompt you type." [cross-session-messaging](https://code.claude.com/docs/en/cross-session-messaging#message-delivery)
  - [inferred] This is the first-party replacement for most of the old system's agent-to-agent bus on one machine. Every delivered message is still a turn in the receiver, though. Worker → Assistant traffic should be rare and summarised, or held (`hold`) until the Assistant's next natural turn.

### Session-scoped scheduling (`/loop`, `CronCreate`)

- [doc] **"A scheduled prompt fires between your turns, not while Claude is mid-response. If Claude is busy when a task comes due, the prompt waits until the current turn ends."** There is no catch-up for missed fires. Up to 50 tasks per session. Recurring tasks expire after 30 days (7 before v2.1.330). Jitter of up to 30 minutes late applies. Tasks fire only while the session runs and is idle. [scheduled-tasks](https://code.claude.com/docs/en/scheduled-tasks#how-session-scoped-scheduled-tasks-run)
- [doc] Durable alternatives: Desktop scheduled tasks (local, fire only while the app is open and the machine is awake, and Desktop on Linux is beta), cloud scheduled tasks (no local files, minimum interval 1 hour), and GitHub Actions. [scheduled-tasks](https://code.claude.com/docs/en/scheduled-tasks#compare-scheduling-options), [desktop-scheduled-tasks](https://code.claude.com/docs/en/desktop-scheduled-tasks)
- [doc] "A session-scoped scheduled task fires on its interval even while the session is idle, sending your full context each time." [costs](https://code.claude.com/docs/en/costs#why-usage-climbs-in-a-long-session)
  - [inferred] `/loop` inside the Assistant's interactive session is the wrong home for an agent's timers: they contend with the principal for the one turn queue, and each fire re-sends the whole conversation. None of the first-party durable schedulers fits a cross-platform, local, always-on install (Desktop is GUI-bound and only beta on Linux, cloud has no local files). **ea needs its own small OS-level scheduler** (systemd user timers / launchd agents, or one ea daemon) that launches `claude -p` workers.

### Hooks

- [doc] Command hooks can run with `async: true` (no timeout enforced, can't block) or `asyncRewake: true` (runs in the background and wakes Claude on exit code 2, with stderr shown as a system reminder). The default timeout is 600 s for `command`. SessionStart hooks run in the background for interactive sessions. [hooks](https://code.claude.com/docs/en/hooks#run-hooks-in-the-background)
  - [inferred] Hooks fit cheap bookkeeping well: writing a session-started record, or injecting "N worker results waiting" as `additionalContext` on `UserPromptSubmit`. That way the Assistant learns of background results on the principal's *next* prompt at zero extra turns, rather than being woken.

### Agent SDK

- [doc] The SDK is "a library that runs the Claude Code binary" with the same tools, hooks, sessions, permissions and memory loading. [agent-sdk/overview](https://code.claude.com/docs/en/agent-sdk/overview)
- [doc] SDK sessions can authenticate with the claude.ai login. The configuration-loading page describes claude.ai connectors as "Loaded when the session authenticates with your claude.ai login. Not loaded when `CLAUDE_CODE_OAUTH_TOKEN` holds a token from `claude setup-token`." [agent-sdk/claude-code-features](https://code.claude.com/docs/en/agent-sdk/claude-code-features)
- [doc] The quickstart steers developers to an API key, and both the overview and the quickstart say: "Unless previously approved, Anthropic does not allow third party developers to offer claude.ai login or rate limits for their products, including agents built on the Claude Agent SDK." [agent-sdk/quickstart](https://code.claude.com/docs/en/agent-sdk/quickstart)
- [doc] SDK sessions support `resume` and `fork`, and transcripts can be mirrored to external storage. [agent-sdk/sessions](https://code.claude.com/docs/en/agent-sdk/sessions)
  - [inferred] Technically the SDK uses whatever credential the binary resolves (precedence below), subscription included. What the terms allow is in section 2. The SDK buys typed control (streaming, `interrupt()`, `canUseTool` callbacks) over `claude -p --output-format stream-json`. It doesn't buy extra concurrency or quota.

## 2. Subscription authentication and what the terms allow

### How credentials resolve

- [doc] Precedence: cloud provider env → `ANTHROPIC_AUTH_TOKEN` → `ANTHROPIC_API_KEY` (always used in `-p` when present) → `apiKeyHelper` → `CLAUDE_CODE_OAUTH_TOKEN` → Anthropic profile → subscription OAuth from `/login`. [authentication](https://code.claude.com/docs/en/authentication#authentication-precedence)
  - [inferred] A stray `ANTHROPIC_API_KEY` in a worker's environment silently moves that worker onto API billing. ea's launcher should scrub it.
- [doc] `claude setup-token` mints a one-year OAuth token "for CI pipelines and scripts", billed to the subscription. It can't do Remote Control or claude.ai connectors. [authentication](https://code.claude.com/docs/en/authentication#generate-a-long-lived-token)
- [doc] Credentials live in the macOS Keychain, or in `~/.claude/.credentials.json` (mode 0600) on Linux/WSL. `CLAUDE_CONFIG_DIR` gives a separate login, settings and history per directory. [authentication](https://code.claude.com/docs/en/authentication)
  - [inferred] Every session of every agent shares the principal's one login and one quota pool. `CLAUDE_CONFIG_DIR` per agent is possible, but it splits session history and settings, and each directory needs its own `/login`.

### Terms (primary sources)

- [doc] Pro/Max/Ultra are governed by the [Consumer Terms](https://www.anthropic.com/legal/consumer-terms) (effective Oct 8, 2025). Section 3 bars accessing the Services "through automated or non-human means, whether through a bot, script, or otherwise", "except when you are accessing our Services via an Anthropic API Key or where we otherwise explicitly permit it." Section 2 forbids sharing account credentials or making the account available to anyone else. [legal-and-compliance](https://code.claude.com/docs/en/legal-and-compliance)
- [doc] The Claude Code legal page, under "Authentication and credential use", says: OAuth "is intended exclusively for purchasers of Claude Free, Pro, Max, Ultra, Team, and Enterprise subscription plans and is designed to support ordinary use of Claude Code and other native Anthropic applications." Developers "building products or services … including those using the Agent SDK, should use API key authentication". "Anthropic does not permit third-party developers to offer Claude.ai login into their own applications, or to route requests through Free, Pro, Max, or Ultra plan credentials on behalf of their users. Moreover, developers may not collect, store, or intermediate Claude.ai credentials or session tokens — sign-in to a Claude account must complete through Anthropic's own flow." It also says this does not "prevent an end user from signing in to the unmodified Claude Code binary with their own Claude subscription". [legal-and-compliance](https://code.claude.com/docs/en/legal-and-compliance#authentication-and-credential-use)
- [doc] "Advertised usage limits for Pro, Max, and Ultra plans assume ordinary, individual usage of Claude Code and the Agent SDK." "Anthropic reserves the right to take measures to enforce these restrictions and may do so without prior notice." [legal-and-compliance](https://code.claude.com/docs/en/legal-and-compliance#usage-policy)
- [doc] Anyone shipping Claude Code inside a product must leave the binary unmodified, keep its built-in auth methods, and must not "pay for, resell, or intermediate Claude usage". "Each end user must authenticate with their own … Claude subscription plan credentials". [legal-and-compliance](https://code.claude.com/docs/en/legal-and-compliance#can-customers-offer-claude-code-in-their-products)

### What that means for ea [inferred]

- **A principal running their own workforce on their own Max plan, through the unmodified `claude` binary (interactive, `-p`, `--bg`, or the SDK driving that binary on his machine):** within the documented pattern. Anthropic documents `-p`, background sessions, scheduled tasks and `setup-token` for scripts, all billed to the subscription. I read that as the "explicitly permit it" exception to the Consumer Terms' automation clause. It is not stated in those words anywhere.
- **Another principal installing ea:** fine, provided *they* sign in through Claude Code's own `/login` on their machine and ea never sees the token. That is the "end user … signing in to the unmodified Claude Code binary with their own Claude subscription" case.
- **Gray zones to stay clear of:**
  - ea's installer capturing or storing `setup-token` output or `.credentials.json` ("collect, store, or intermediate").
  - Any shared hosted ea serving more than one person on one plan (account-sharing clause).
  - Very heavy 24/7 fan-out. "Ordinary, individual usage" is undefined, and enforcement can come without notice.
- **Agent SDK on the subscription:** technically works. The documented prohibition targets *third-party developers offering claude.ai login in their products*. A personal tool used by its author falls outside that wording, but no page explicitly blesses it. If ea is ever distributed widely, the conservative path is that each principal's ea drives *their own* signed-in `claude` binary. That fits either way.

## 3. Concurrency and rate limits on Max

- [doc] "Pro and Max plans have a five-hour session limit and a weekly limit … shared across Claude and Claude Code." Max also has a separate weekly limit for Fable. No numbers are published. ([support article](https://support.claude.com/en/articles/11145838-using-claude-code-with-your-pro-or-max-plan), updated Oct 30, 2026.)
- [doc] No documented cap on concurrent local sessions. Explicit numeric caps that exist: Remote Control server `--capacity` default 32; 50 scheduled tasks per session; 50 queued cross-session messages per receiver. [remote-control](https://code.claude.com/docs/en/remote-control), [scheduled-tasks](https://code.claude.com/docs/en/scheduled-tasks), [cross-session-messaging](https://code.claude.com/docs/en/cross-session-messaging#limitations)
- [doc] Quota scales linearly with parallel sessions (agent-view Limitations, quoted above). Hidden drains on an idle session include scheduled tasks, background-command check-ins, cross-session messages, goal check-ins, subagents and compaction, and each one re-sends the full context. [costs](https://code.claude.com/docs/en/costs#why-usage-climbs-in-a-long-session)
- [doc] When a limit is hit: "You've hit your session limit / weekly limit" is shared across models. Since v2.1.234 a session can wait and auto-continue after the reset (`autoContinueAtUsageLimit`). [costs](https://code.claude.com/docs/en/costs#when-a-developer-asks-about-a-limit)
- [doc] `-p` emits `system/api_retry` events with `error: rate_limit` etc. [headless](https://code.claude.com/docs/en/headless#handle-api-retries)
  - [inferred] ea's real budget is the shared 5-hour and weekly window across the whole workforce, the Assistant included. A runaway timer can lock the principal out of their own Assistant. ea should:
    - keep worker sessions short-lived, starting fresh with small context rather than one long-lived worker per agent;
    - put workers on cheaper models;
    - track `total_cost_usd` / usage per job;
    - back off on `rate_limit`;
    - reserve headroom for the interactive session.

## 4. How the old single-session-per-agent design got bogged down

Source: the old system's own design docs and issue tracker (private). Only the generic patterns are summarised here.

**Design.** A daemon owned a message bus and a timer scheduler. Each agent was exactly one long-lived Claude Code session. A helper MCP server pushed a "wake" into that session whenever a message or timer fire arrived for the agent. Every timer, chat message and agent-to-agent message ended up as a wake into **the agent's one session**, the same session the principal talked to.

**Patterns that went wrong:**

- **Volume.** Dozens of recurring jobs, including frequent round-the-clock heartbeats that did useless work overnight, added up to on the order of a hundred or more wakes per agent per day.
- **Every wake was a full turn in the principal's session.** Each one cost a full model turn just to fetch the pending items. Claude Code queues events until the current turn ends ([channels-reference](https://code.claude.com/docs/en/channels-reference)), so timers queued behind the principal and the principal queued behind timers.
- **Empty and duplicate wakes.** When the relay degraded, wakes for already-empty queues still fired as real interrupts. Message bursts produced one wake per message instead of one per burst.
- **Silent degradation.** A long-lived relay could break after a daemon restart and stay broken for days. Health checks stayed green because they ran over the outbound path, which still worked, and only a session restart cleared the fault.
- **A second session per agent broke identity.** Identity was per agent, not per session, so two concurrent sessions of one agent looked identical to peers and raced to drain one shared inbox. Messages appeared to vanish.
- **The scheduler's own store contended.** A SQLite store without WAL or a busy timeout hit `database is locked` and crashed the scheduler.
- **Single point of failure.** One accidental process kill took down the daemon and every scheduled job at once.

[inferred] Root cause: **one session per agent** treated as both the conversational face *and* the job runner. The fix that matches the GLOSSARY ("an agent may have several [sessions] at once, all sharing its memory") is to split roles:

- The **interactive session** is reserved for the principal. It is never woken by timers. It learns of background results through a hook-injected summary on the principal's next prompt, or through a rare, deliberate cross-session message for urgent items.
- **Worker sessions** are short `claude -p` runs (not `--bare`), one per job fire, each a fresh session or a fork of a seed session. An OS-level timer or ea's daemon launches them. They write results through ea's CLI into structured storage, and they die when done. No long-lived relay can rot.
- **Identity per session, not per agent.** Every record a session writes carries `agent` + `session_id`, so sibling sessions are distinguishable.
- **Liveness probes on the inbound path**, not on outbound sends.

## 5. File locking and contention on shared memory

- [doc] Claude Code auto memory lives at `~/.claude/projects/<project>/memory/`, shared by every worktree and subdirectory of one repo. Sessions write it with the ordinary `Write`/`Edit` tools. [memory](https://code.claude.com/docs/en/memory), [agent-sdk/claude-code-features](https://code.claude.com/docs/en/agent-sdk/claude-code-features)
- [doc] `Edit` succeeds on a file that changed since Claude last read it if `old_string` still matches the current content exactly. The result then notes the other changes so Claude re-reads the file. [tools-reference](https://code.claude.com/docs/en/tools-reference)
- [doc] Concurrent resumes of one session interleave writes into one transcript and lose messages ([sessions](https://code.claude.com/docs/en/sessions)). Remote Control `--spawn same-dir` sessions "can conflict if editing the same files" ([remote-control](https://code.claude.com/docs/en/remote-control)).
- [inferred] No Claude Code page documents any cross-process lock on memory files, CLAUDE.md, or arbitrary files. `Edit`'s exact-match check catches some stale-edit races. `Write` (whole-file overwrite) can still clobber a sibling's update made between read and write. Several sessions of one agent editing the same markdown is last-writer-wins. Consequences for ea:
  - Agent memory lives behind **ea's CLI** over SQLite (WAL mode + `busy_timeout`, the lesson from section 4) or append-only JSONL with a single writer or `flock`. This matches the map's standing preference for structured data over markdown.
  - Turn off Claude Code's own auto memory for worker sessions (`CLAUDE_CODE_DISABLE_AUTO_MEMORY=1` / `autoMemoryEnabled: false`) so it can't become a second, unlocked memory store.
  - Keep each agent's CLAUDE.md read-mostly. The principal or one designated session edits it.

## 6. Starting sessions with no interactive acceptance

Principal's requirement (scope addition 2026-12-02): the old system's wake path uses a development channel that has to be accepted by hand every time the Assistant starts. ea must start every agent session with standard, supported mechanisms that need **no** interactive acceptance.

### Why the old wake path needs a human every start

- [doc] During the research preview, custom (non-allowlisted) channels load only with `--dangerously-load-development-channels`. On start, "Claude Code first shows a full-screen warning dialog listing the development channels you're loading. Select **I am using this for local development** to continue". [channels-reference](https://code.claude.com/docs/en/channels-reference#test-during-the-research-preview)
- [doc] "Run the development flag in an interactive session, where Claude Code can show the confirmation prompt. If you pass it in non-interactive mode with `-p` or through the Agent SDK, Claude Code ignores the flag and the channel doesn't register." The CLI reference agrees: "Prompts for confirmation, so it takes effect in interactive sessions. With `-p`, Claude Code ignores the flag." [channels-reference](https://code.claude.com/docs/en/channels-reference#test-during-the-research-preview), [cli-reference](https://code.claude.com/docs/en/cli-reference)
- [doc] Only plugins on Anthropic's allowlist register through plain `--channels` (Telegram, Discord, iMessage, fakechat). Only Team/Enterprise admins can replace the allowlist (`allowedChannelPlugins`). Pro/Max users have no way to add their own plugin to it. [channels](https://code.claude.com/docs/en/channels#research-preview)
- [inferred] **A custom channel cannot be a hands-off wake path on a consumer plan today.** The prompt is by design, appears every start, and the flag is a no-op in exactly the headless modes ea needs. Channels as a whole are a research preview whose "flag syntax and protocol contract may change". ea v1 should not depend on channels.

### Supported prompt-free ways to drive a session

| Mechanism | How input arrives | Source |
|---|---|---|
| `claude -p "<prompt>"` (+ `--resume <id>` / `--fork-session`) | One prompt per process. A fresh process per job fire. | [headless](https://code.claude.com/docs/en/headless) [doc] |
| `claude -p --input-format stream-json --output-format stream-json --verbose` | A long-lived process reading newline-delimited user messages on stdin. Messages queued mid-turn start the next turn. `--replay-user-messages` acknowledges each one. | [cli-reference](https://code.claude.com/docs/en/cli-reference) [doc] |
| Agent SDK streaming input (`ClaudeSDKClient.query()` in Python, an async-generator `prompt` in TS) | Messages pushed from ea's own code into an open session. `interrupt()` stops a response and keeps the session. Messages sent before the interrupt "still reach Claude once the interrupted response ends." | [agent-sdk/streaming-vs-single-mode](https://code.claude.com/docs/en/agent-sdk/streaming-vs-single-mode) [doc] |
| Cross-session `SendMessage` / posting to `CLAUDE_CODE_MESSAGING_SOCKET` | Same-machine message into a running session (including a `-p` worker). Needs `crossSessionInbound: accept` for unattended delivery. Not available under `--bare`. | [cross-session-messaging](https://code.claude.com/docs/en/cross-session-messaging) [doc] |

Prompts that can still block an unattended start, and how to pre-empt each:

- **Tool permission prompts** [doc]: pre-approve with `--allowedTools` or `permissions.allow`, set a baseline with `--permission-mode auto|acceptEdits|dontAsk`, answer from code with `PermissionRequest` hooks or the SDK's `canUseTool`, and use `--permission-prompts none` or `permissions.denyInsteadOfPrompting` so anything unresolved is denied rather than waited on. In `-p` with no mode set, runs start in Manual mode (v2.1.302+), where a call that needs approval is denied unless something approves it. [headless](https://code.claude.com/docs/en/headless#auto-approve-tools)
- **Workspace trust** [doc]: `-p` "shows no workspace trust dialog". `claude --bg` and agent view check trust first, and from a script with no dialog they fail with `Workspace not trusted`. [headless](https://code.claude.com/docs/en/headless#start-faster-with-bare-mode), [agent-view](https://code.claude.com/docs/en/agent-view)
- **One-time dialogs** [doc]: `bypassPermissions` shows a warning dialog the first time it starts an interactive session, and auto mode shows a first-run notice. [permission-modes](https://code.claude.com/docs/en/permission-modes)
  - [inferred] These are one-time. ea's installer can walk the principal through the first interactive run (login + trust) once, so they never recur.
- **Login** [doc]: a one-time `/login` (or `claude auth login`) in Anthropic's own browser flow. Tokens refresh automatically until they expire. [authentication](https://code.claude.com/docs/en/authentication)

[inferred] **Recommended v1 path.** ea's own small daemon/scheduler (or OS timers) launches each session as `claude -p` or as an Agent SDK client, with permissions fully pre-decided in a per-agent `--settings` file. Event delivery that the old system did via channel wakes becomes:

- ea's daemon writing to `stdin` of a stream-json worker, or calling `query()` on an SDK client it owns; or
- a fresh `-p` run per event.

Nothing needs a human at start. The principal's interactive Assistant session is the one place a human is present anyway. It still gets no machine wakes (section 4).

### Can ea, installed by other principals, run on each principal's own subscription login?

What the docs state [doc] ([legal-and-compliance](https://code.claude.com/docs/en/legal-and-compliance), [agent-sdk/overview](https://code.claude.com/docs/en/agent-sdk/overview)):

- **Allowed:** "an end user … signing in to the unmodified Claude Code binary with their own Claude subscription, including where a platform hosts Claude Code". A product that runs Claude Code must leave the binary unmodified, must not "remove, disable, or restrict any authentication method built into it (including … signing in with a Claude account)", and each end user authenticates "with their own … Claude subscription plan credentials", billed to them.
- **Not allowed:** for third-party developers, "offer Claude.ai login into their own applications", "route requests through Free, Pro, Max, or Ultra plan credentials on behalf of their users", "collect, store, or intermediate Claude.ai credentials or session tokens". "Sign-in to a Claude account must complete through Anthropic's own flow." On the SDK specifically: "Unless previously approved, Anthropic does not allow third party developers to offer claude.ai login or rate limits for their products, including agents built on the Claude Agent SDK."
- **Scale:** limits "assume ordinary, individual usage of Claude Code and the Agent SDK". The Consumer Terms forbid account sharing.

My reading [inferred]:

- **Yes, if ea is shaped as "a tool that runs the principal's own, unmodified, self-signed-in Claude Code"**:
  - The principal installs Claude Code from Anthropic and runs `claude` / `/login` themselves in Anthropic's flow.
  - ea invokes the `claude` binary (`-p`, stream-json, or the SDK, which runs that binary) and inherits whatever credential Claude Code resolved.
  - ea never reads, copies, stores or forwards `.credentials.json`, Keychain entries or `setup-token` output, and has no login UI of its own.
  - One install per principal, on their machine, billed to their plan. That is the documented-allowed "end user signs in to the unmodified binary" pattern. Each principal is both developer-of-record and end user of their own install. Nobody intermediates anyone else's usage.
- **Riskier:**
  - ea as an *Agent SDK app* whose docs or installer tell other people to use their claude.ai login. The SDK note bans third-party developers "offer[ing] claude.ai login … for their products" unless approved, and arguably a distributed ea makes its author that third-party developer. Shelling out to the user's own `claude` binary keeps ea on the clearly documented side. The SDK reaches the same binary, but the SDK-specific wording makes it the grayer route.
  - Having ea's installer run `claude setup-token` and save the token for the user is "collect, store" territory. Avoid it.
  - Any hosted or multi-user ea, or one plan shared between principals (e.g. one principal's plan serving another principal's install) breaks the account-sharing and intermediation clauses. Each principal needs their own plan.
- **Unresolved:** no page explicitly says "a personal multi-agent orchestrator distributed to friends and family may drive the user's subscription via `-p`/SDK". If ea is ever distributed beyond its first principals, ask Anthropic ("unless previously approved" implies an approval route exists) or offer API-key auth as the alternative.

## 7. Options matrix for ea v1 [inferred]

| Need | Best fit | Why not the others |
|---|---|---|
| Principal ↔ Assistant chat | One interactive `claude` session (optionally Remote Control for the phone) | — |
| Timer / triggered job | OS timer or ea daemon → `claude -p` worker (subscription, not `--bare`, `--permission-mode auto` or tight `--allowedTools`, `--permission-prompts none`) | `/loop` blocks behind the principal and resends full context; Desktop tasks are GUI-bound and beta on Linux; cloud tasks have no local files |
| Long-running background task the principal may peek at | `claude --bg` (optional, research preview) or a `-p` worker | — |
| Worker → Assistant handoff | Structured record via ea CLI, plus a `UserPromptSubmit` hook that surfaces "N new results". `SendMessage` only for urgent items | Every delivered message costs the receiver a turn |
| External events (chat, webhooks) | Route to a worker session, not the interactive one. Channels only if the principal wants them inline | Channels serialise into one session |
| Typed programmatic control | Agent SDK driving the local binary under the principal's login | Same quota, same terms. Only worth it for streaming and `interrupt()` |

## Open questions for later tickets

- Is undocumented-but-plausible SDK-on-subscription acceptable to the principal, or should ea shell out to `claude -p` only? (Same quota and terms either way. The `-p` path is the most clearly documented.)
- Where the scheduler lives (systemd/launchd per job vs one ea daemon) belongs to the map's "Scheduling and timers" gap.
- Pin a minimum Claude Code version and test the `--bare`-default change before it lands.
