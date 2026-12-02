# Research: keeping a session responsive with subagents

Ticket: [#21](https://github.com/jeffrichley/ea/issues/21) · Map: [#1](https://github.com/jeffrichley/ea/issues/1) · Builds on [#7](https://github.com/jeffrichley/ea/issues/7) ([findings](https://github.com/jeffrichley/ea/blob/research/claude-code-concurrency/research/claude-code-concurrency.md)). Read 2026-12-02 against Claude Code v2.1.334 (installed locally, `claude --version`).

Question: how does a conversational **session** stay responsive while **subagents** and other background work run? Specifically: does it block, how do results get back mid-conversation, what are the limits and the subscription cost, and what does the Agent SDK offer?

Tags: **[doc]** means an Anthropic primary source states it (URL given, all read 2026-12-02). **[inferred]** means it's my reading and isn't stated anywhere. Base URL: `https://code.claude.com/docs/en/`.

#7 already covers these, so this file doesn't repeat them: one session is serial, timers and cross-session messages each cost a full-context turn, `claude -p` and `--bg` worker sessions, subscription auth, and locking.

## TL;DR

1. **Background is now the default, so the session doesn't block.** In an interactive session, fork mode is on by default and subagents start in the background. The principal keeps typing, and messages typed during a turn reach Claude between tool calls.
2. **Every result comes back as a turn.** A finished background subagent's report arrives as a *task notification*. If the session is busy, the report is read in a later turn. If the session is idle, a synthetic turn is injected. Each delivery re-sends the full context and puts the report into the chat's context.
3. **Background subagents raise their permission prompts in the main session.** A subagent that hits an unapproved tool interrupts the principal's conversation. For ea, every subagent's tools must be pre-approved. Subagents can't ask questions: `AskUserQuestion` is removed.
4. **A subagent lives inside its parent session.** It has no memory of its own, it is capped (at least 20 concurrent, 3 levels deep by default), its toolset is reduced in the background, and its work belongs to the session process. That matches ea's glossary: subagents handle short, self-contained work spun off mid-conversation. Durable or scheduled work goes to worker sessions (#7).
5. **Cost.** Each subagent draws the same subscription limits as the chat. Forks share the parent's prompt cache, which makes them cheaper than a fresh subagent. Smaller models per subagent are supported. Anthropic measured multi-agent use at about 15× chat tokens.
6. **The Agent SDK gives the controls an ea daemon needs.** It emits `task_started` / `task_progress` / `task_notification` events (so progress shows without spending model turns) and offers per-message `priority` (`now` / `next` / `later`), `shouldQuery: false` to add context without a turn, `backgroundTasks()`, `interrupt()`, and spend, depth and concurrency caps. The richest controls are TypeScript-only.

## 1. Does the session block?

- [doc] "**Foreground** subagents block the main conversation until they finish. **Background** subagents run concurrently while you continue working." "With nothing configured, a subagent other than web-fetch that Claude spawns from your main conversation starts in the background." [sub-agents#run-subagents-in-foreground-or-background](https://code.claude.com/docs/en/sub-agents#run-subagents-in-foreground-or-background)
- [doc] In interactive terminal, VS Code and desktop sessions, subagents run in the background "because fork mode is on". While fork mode is on, Claude "can't wait for a subagent other than web-fetch" in those sessions. Fork mode has been on by default since v2.1.302, and in interactive terminal sessions since v2.1.232. In `claude -p` and the SDK, "Claude can wait, on its own judgment or when you ask". [sub-agents#turn-fork-mode-off](https://code.claude.com/docs/en/sub-agents#turn-fork-mode-off)
- [doc] SDK: the Agent tool result is `status: "async_launched"` for a background run. "Claude waits when its next action needs the report: the call blocks and returns `status: "completed"`." `AgentDefinition.background: true` forces a subagent into the background. [agent-sdk/subagents#choose-whether-claude-waits-for-subagents](https://code.claude.com/docs/en/agent-sdk/subagents)
- [doc] A running foreground subagent or Bash command moves to the background with Ctrl+B (SDK: `backgroundTasks()`). `CLAUDE_CODE_DISABLE_BACKGROUND_TASKS=1` turns all of this off, and so does `--bare`. [interactive-mode#background-bash-commands](https://code.claude.com/docs/en/interactive-mode#background-bash-commands), [agent-sdk/typescript#backgroundtasks](https://code.claude.com/docs/en/agent-sdk/typescript), [headless](https://code.claude.com/docs/en/headless)
- [doc] Messages the principal types during a turn are **queued**: "if you queue a message while Claude is running tool calls, Claude Code passes it to Claude as soon as those tool calls finish, within the same turn." With `Ctrl+Enter` (v2.1.275+), running shells and subagents move to the background and Claude reads the message in the same turn. If Claude is only writing a response, the turn is interrupted (v2.1.281+). [interactive-mode#queue-messages-while-claude-works](https://code.claude.com/docs/en/interactive-mode#queue-messages-while-claude-works)
- [doc] The `/subtask <task>` command forks the conversation into a background subagent shown in a panel below the prompt. "When it finishes, its result arrives as a message in your main conversation." [sub-agents#fork-the-current-conversation](https://code.claude.com/docs/en/sub-agents#fork-the-current-conversation)
- [inferred] Responsiveness has a floor even with everything in the background. The principal's message waits for the current model generation or tool call to finish (or interrupts a pure-text response). Each delegation is a short turn that spawns a subagent and returns. The session is "responsive" in the sense that it is never parked on long work. It still handles one turn at a time.

## 2. How results and notifications get back

- [doc] "A background subagent's results reach Claude as a completion notification in a later turn. Claude waits for that notification before reporting the subagent's results, and if you ask about progress first, it reports that the subagent is still running." The notification "is marked as an automated event rather than a message from you." [sub-agents](https://code.claude.com/docs/en/sub-agents#tools-permissions-and-results-of-background-subagents)
- [doc] SDK: origin kind `task-notification` is a "synthetic turn injected for a delivery that arrives without a fresh user prompt, such as a finished background task". Claude Code prepends a notice "that no human input has occurred, so the model doesn't treat the notification as a user instruction or approval". "Before v2.1.205, Claude Code left the notice off notifications that arrived while the session was idle", which confirms that idle sessions do receive them as a new turn. [agent-sdk/typescript#sdktasknotificationmessage](https://code.claude.com/docs/en/agent-sdk/typescript)
- [doc] `SDKTaskNotificationMessage` (`type: "system", subtype: "task_notification"`) carries `task_id`, `run_id`, `status` (`completed` / `failed` / `stopped`), `output_file`, `summary` and `usage` (`total_tokens`, `tool_uses`, `duration_ms`). It covers background Bash commands, Monitor watches and background subagents. `task_started`, `task_progress` (with optional one-line `agentProgressSummaries`), `task_updated` and `background_tasks_changed` (the full live set) are emitted alongside it. [agent-sdk/typescript](https://code.claude.com/docs/en/agent-sdk/typescript)
- [doc] Python SDK has `TaskNotificationMessage` and `ClaudeSDKClient.stop_task(task_id)`. [agent-sdk/python](https://code.claude.com/docs/en/agent-sdk/python)
- [doc] Results consume the parent's context: "Running many subagents that each return detailed results can consume significant context." Only the final report returns, not intermediate tool calls. [sub-agents](https://code.claude.com/docs/en/sub-agents)
- [doc] Errors: a background subagent cut off by an API error such as a usage limit "is marked failed, and the message Claude receives when it ends names the API error and includes the subagent's last output." [sub-agents#api-errors-in-subagents](https://code.claude.com/docs/en/sub-agents#api-errors-in-subagents)
- [doc] Follow-ups: Claude continues a finished subagent with `SendMessage` (by ID or name). The subagent resumes in the background with its full history. A subagent stopped by the user (`x` in `/tasks`) doesn't auto-resume. Transcripts live at `~/.claude/projects/{project}/{sessionId}/subagents/agent-{agentId}.jsonl` and are deleted after `cleanupPeriodDays` (default 30). [sub-agents#resume-subagents](https://code.claude.com/docs/en/sub-agents#resume-subagents)
- [doc] Hooks: `SubagentStart` and `SubagentStop` fire per subagent. `SubagentStop` receives `agent_transcript_path` and `last_assistant_message`, and its `additionalContext` goes to the *subagent*, not the parent. "To inject context into the parent session after a subagent returns, use a `PostToolUse` hook on the `Agent` tool instead." The `idle_prompt` notification is held while "a background subagent is still running". [hooks#subagentstop](https://code.claude.com/docs/en/hooks#subagentstop), [hooks#notification](https://code.claude.com/docs/en/hooks#notification)
- [inferred] No documented setting holds task notifications until the principal is idle. `crossSessionInbound: hold` covers only cross-session messages. A burst of subagent completions therefore lands as turns in the chat when they finish, interleaved with the principal's messages. To control *when* results surface, have subagents write results to ea's store and return a one-line pointer. Anthropic's research system describes the same pattern: "Subagents call tools to store their work in external systems, then pass lightweight references back to the coordinator." [anthropic.com/engineering/multi-agent-research-system](https://www.anthropic.com/engineering/multi-agent-research-system)

## 3. Permissions and interaction

- [doc] "Background subagents surface every permission prompt in your main session." The prompt names the subagent, and Esc denies that one call without stopping it. A session-lasting grant applies "to the whole session, including your main conversation". [sub-agents](https://code.claude.com/docs/en/sub-agents#tools-permissions-and-results-of-background-subagents)
- [doc] `AskUserQuestion` is removed from every subagent. [sub-agents#available-tools](https://code.claude.com/docs/en/sub-agents#available-tools)
- [doc] Background subagents get a reduced built-in toolset: Read, Grep, Glob, LSP, Bash, PowerShell, Edit, Write, NotebookEdit, WebFetch, WebSearch, TodoWrite, Skill, ToolSearch, worktree tools, Monitor, TaskStop, SendMessage and a few others, plus every MCP tool. "Don't rely on other built-in tools in a background subagent". Forks keep the parent's exact tool pool. [sub-agents#available-tools](https://code.claude.com/docs/en/sub-agents#available-tools)
- [inferred] For ea, an unapproved tool call in any subagent becomes a dialog in the principal's chat or PWA. Pre-decide subagent permissions (`tools` lists, allow rules, a `PermissionRequest` hook or SDK `canUseTool`) so the principal is asked only about things they actually need to decide.

## 4. Limits

| Limit | Default | Knob | Source |
| :- | :- | :- | :- |
| Concurrent subagents per session | "at least 20" | `CLAUDE_CODE_MAX_CONCURRENT_SUBAGENTS`. Resumes can exceed it | [doc] [sub-agents](https://code.claude.com/docs/en/sub-agents) |
| Nesting depth | 3 layers below main | `CLAUDE_CODE_MAX_SUBAGENT_SPAWN_DEPTH` (`1` = no nesting) | [doc] [agent-sdk/subagents](https://code.claude.com/docs/en/agent-sdk/subagents) |
| Turns per subagent | none | `maxTurns` (output marked partial, resumable) | [doc] [agent-sdk/subagents](https://code.claude.com/docs/en/agent-sdk/subagents) |
| Spend per SDK query | none | `maxBudgetUsd`: refuses new spawns, stops running background subagents | [doc] [agent-sdk/subagents](https://code.claude.com/docs/en/agent-sdk/subagents) |
| Background Bash in unattended runs (`-p`, SDK) | 30 min (10 min for text-prompt `-p`), max 2 h | `BASH_DEFAULT_TIMEOUT_MS`, `BASH_MAX_TIMEOUT_MS`. No limit in interactive sessions | [doc] [tools-reference#time-limit-for-background-commands](https://code.claude.com/docs/en/tools-reference#time-limit-for-background-commands) |
| `-p` waiting for background subagents at exit | 10 min idle cap | `CLAUDE_CODE_PRINT_BG_WAIT_CEILING_MS` | [doc] [headless#background-tasks-at-exit](https://code.claude.com/docs/en/headless#background-tasks-at-exit) |
| Monitor watch | 5 min default, 30 max | per-call `timeout_ms` | [doc] [tools-reference#monitor-tool](https://code.claude.com/docs/en/tools-reference#monitor-tool) |

- [doc] Nesting in interactive sessions: "only the top-level subagent's summary returns to you". In `-p`/SDK, "a background nested subagent reports to the main conversation if it outlasts its spawner." [sub-agents](https://code.claude.com/docs/en/sub-agents)
- [doc] Background tasks "are automatically cleaned up when Claude Code exits". `Ctrl+X Ctrl+K` stops all background subagents. [interactive-mode](https://code.claude.com/docs/en/interactive-mode)
- [inferred] A subagent is part of its session's process. If the Assistant's session restarts, in-flight subagents are gone (their transcripts remain and can be resumed). Anything that must survive a restart, run on a schedule, or outlive the conversation belongs in a worker session or ea's task ledger, not a subagent.

## 5. Quota cost on a subscription

- [doc] "Each subagent runs in its own context window and sends its own requests, which count toward the same usage limits as your main conversation." [sub-agents](https://code.claude.com/docs/en/sub-agents)
- [doc] Under "Why usage climbs in a long session": "every subagent, and every agent a dynamic workflow spawns, sends its own requests on top of the main conversation's." `/usage` attributes usage to subagents. [costs#why-usage-climbs-in-a-long-session](https://code.claude.com/docs/en/costs#why-usage-climbs-in-a-long-session)
- [doc] A fork's "first request reuses the parent's prompt cache. Because of that reuse, a fork costs less than a fresh subagent for tasks that need the same context." Non-fork subagents have a separate cache. [sub-agents#how-forks-differ-from-other-subagents](https://code.claude.com/docs/en/sub-agents#fork-the-current-conversation)
- [doc] Model per subagent: invocation `model`, then definition `model`, then `CLAUDE_CODE_SUBAGENT_MODEL`, then parent model. Anthropic's advice: "For simple subagent tasks, specify `model: haiku`." [sub-agents#choose-a-model](https://code.claude.com/docs/en/sub-agents#choose-a-model), [costs](https://code.claude.com/docs/en/costs#choose-the-right-model)
- [doc] Anthropic's own measurement: "agents typically use about 4× more tokens than chat interactions, and multi-agent systems use about 15× more tokens than chats." [multi-agent-research-system](https://www.anthropic.com/engineering/multi-agent-research-system)
- [doc] With the `claude_code` preset on Opus 5, Claude Code tells Claude not to call the Agent tool unless asked. Opus 5 "delegates to subagents more readily than earlier models", so set the depth, concurrency and spend limits. [agent-sdk/subagents#run-opus-5-with-subagents](https://code.claude.com/docs/en/agent-sdk/subagents)
- [inferred] Each delegation costs roughly a spawn turn in the chat, the subagent's own run, and a delivery turn in the chat that re-sends the full context. A long-lived Assistant session has a large context, so frequent small delegations are dominated by the two chat turns. Batch delegations, keep reports short, and send non-urgent results to the store instead of the chat.

## 6. Agent SDK equivalents (for an ea daemon that owns sessions)

- [doc] Streaming input keeps one session open for a chat. `interrupt()` stops a response and keeps the session. Queued messages still run afterwards, and the receipt lists `still_queued`. [agent-sdk/streaming-vs-single-mode](https://code.claude.com/docs/en/agent-sdk/streaming-vs-single-mode), [agent-sdk/typescript](https://code.claude.com/docs/en/agent-sdk/typescript)
- [doc] `SDKUserMessage.priority`: `'next'` (default) is read after the current tool calls, `'later'` waits for a new turn, and `'now'` with `origin: { kind: "human" }` (v2.1.286+) moves shells, subagents and MCP calls to the background and is read in the same turn. `shouldQuery: false` "append[s] the message to the transcript without triggering an assistant turn … merged into the next user message", meant for injecting out-of-band context "without spending a model call on it". [agent-sdk/typescript#sdkusermessage](https://code.claude.com/docs/en/agent-sdk/typescript)
- [doc] `agents` option / `AgentDefinition` fields include `background`, `model`, `effort`, `maxTurns`, `tools`/`disallowedTools`, `permissionMode`, `memory`, `skills`, and (TS only) `omitClaudeMd` and `autoCompactWindow`. Subagent messages carry `parent_tool_use_id` (TS also has `agent_id`). [agent-sdk/subagents](https://code.claude.com/docs/en/agent-sdk/subagents)
- [doc] The `Workflow` tool (TS SDK v0.3.149+) is for runs that coordinate "dozens to hundreds of agents", moving orchestration out of the conversation. [agent-sdk/subagents#scale-up-with-dynamic-workflows](https://code.claude.com/docs/en/agent-sdk/subagents)
- [inferred] The Python SDK reference doesn't document `priority` or `shouldQuery`. If ea's daemon depends on them, that points toward the TypeScript SDK, or toward the stream-json control protocol directly.

## 7. What this means for ea [inferred]

**Runtime**
- The Assistant's session delegates through background subagents, which is already Claude Code's default, plus `Ctrl+Enter` / `priority: 'now'` semantics for the principal's messages. Principal input should never wait behind delegated work.
- The ea daemon (per #9 it owns sessions) drives the Assistant via the SDK. It renders `task_started` / `task_progress` / `task_notification` events in the PWA as live status at zero model cost. Progress questions ("is it done?") are answered from those events, not by waking the model.
- Subagent permissions are pre-decided per subagent definition. Unapproved prompts would land in the principal's chat.
- Set conservative caps in the Assistant's environment, for example `CLAUDE_CODE_MAX_SUBAGENT_SPAWN_DEPTH=1`, a modest `CLAUDE_CODE_MAX_CONCURRENT_SUBAGENTS`, and cheap models for routine subagents. They protect the shared subscription limits (#7).
- Results: subagents write full output to ea's store and return a short pointer. Urgent results surface as their own delivery turn. For non-urgent ones, the daemon can inject them with `shouldQuery: false` on the principal's next message (or with #7's `UserPromptSubmit` hook in a plain CLI session).

**Workforce**
- Keep the glossary line: a subagent is a throwaway helper of one session with no memory or area. Handing work to a *workforce agent* goes through ea's task ledger and that agent's worker session (#7), not through the Agent tool. That keeps ownership, memory and survival across restarts with the agent that owns the area.
- Rule of thumb: use a subagent for minutes-long, self-contained work the session needs back during this conversation. Use a worker session for scheduled, long, or restart-surviving work, or work that belongs to another agent's area.
- Subagent definitions (`.claude/agents/*.md` or SDK `agents`) are per agent/session configuration that ea ships. They aren't workforce members and don't need identities.

## Sources (all read 2026-12-02)

- https://code.claude.com/docs/en/sub-agents
- https://code.claude.com/docs/en/agent-sdk/subagents
- https://code.claude.com/docs/en/agent-sdk/typescript
- https://code.claude.com/docs/en/agent-sdk/python
- https://code.claude.com/docs/en/agent-sdk/streaming-vs-single-mode
- https://code.claude.com/docs/en/interactive-mode
- https://code.claude.com/docs/en/tools-reference
- https://code.claude.com/docs/en/headless
- https://code.claude.com/docs/en/hooks
- https://code.claude.com/docs/en/costs
- https://code.claude.com/docs/en/env-vars
- https://code.claude.com/docs/en/cross-session-messaging
- https://www.anthropic.com/engineering/multi-agent-research-system
- Local: Claude Code v2.1.334 (`claude --version`, `claude --help`)
