# Multi-agent orchestration patterns

Ticket: [#23](https://github.com/jeffrichley/ea/issues/23). Question: when does an orchestrator-plus-workers design help, when does it hurt, and what makes it work? The answer has to cover two cases: the Assistant delegating to workforce agents, and a session spinning off subagents.

All sources are public and were read 2026-12-02. Each claim is tagged **[documented]** (the cited source says it) or **[inferred]** (my conclusion for ea). Words follow `GLOSSARY.md`: an *agent* is a workforce member, and a *subagent* is a short-lived helper.

Not repeated here: Claude Code's concurrency and subscription facts ([#7](https://github.com/jeffrichley/ea/issues/7)) and the open-source workforce survey ([#4](https://github.com/jeffrichley/ea/issues/4)).

## Sources

| # | Source | Date | Kind |
|---|---|---|---|
| A1 | Anthropic, [Building effective agents](https://www.anthropic.com/engineering/building-effective-agents) | 2024-12-19 | Vendor engineering post |
| A2 | Anthropic, [How we built our multi-agent research system](https://www.anthropic.com/engineering/multi-agent-research-system) | 2025-06 | Vendor engineering post, production system |
| A3 | Anthropic, [Effective context engineering for AI agents](https://www.anthropic.com/engineering/effective-context-engineering-for-ai-agents) | 2025-09-29 | Vendor engineering post |
| A4 | Anthropic, [Building multi-agent systems: when and how to use them](https://claude.com/blog/building-multi-agent-systems-when-and-how-to-use-them) | 2026-01-23 | Vendor guidance |
| A5 | Anthropic, [Harness design for long-running apps](https://www.anthropic.com/engineering/harness-design-long-running-apps) | 2026-03-24 | Vendor engineering post |
| C1 | Claude Code docs, [Subagents](https://code.claude.com/docs/en/sub-agents) | read 2026-12-02 | Official docs |
| C2 | Claude Code docs, [Agent teams](https://code.claude.com/docs/en/agent-teams) | read 2026-12-02 | Official docs (experimental feature) |
| K1 | Cognition (Walden Yan), [Don't build multi-agents](https://cognition.com/blog/dont-build-multi-agents) | 2025-06-12 | Counterpoint from a vendor of a coding agent |
| P1 | Cemri et al., [Why do multi-agent LLM systems fail?](https://arxiv.org/abs/2503.13657) (arXiv 2503.13657 v3) | 2025-03, rev. 2025-10 | Preprint, UC Berkeley; 1,600+ annotated traces |
| P2 | Kim et al., [Towards a science of scaling agent systems](https://arxiv.org/abs/2512.08296) (arXiv 2512.08296 v3; [HTML](https://arxiv.org/html/2512.08296v3)) | 2025-12, rev. 2026-04 | Preprint, Google Research et al.; controlled study of 260 configurations |

P1 and P2 are preprints, not peer reviewed. They are well cited and come from credible groups.

## 1. When orchestrator-plus-workers helps

- **[documented]** Use the simplest thing that works. Add agents only when they measurably help. Agentic systems "trade latency and cost for better task performance" and risk "compounding errors" (A1). A4: "Start with the simplest approach that works, and add complexity only when evidence supports it."
- **[documented]** A1 describes the orchestrator-workers pattern as "a central LLM dynamically breaks down tasks, delegates them to worker LLMs, and synthesizes their results." It fits "complex tasks where you can't predict the subtasks needed."
- **[documented]** A4 names three situations that justify multiple agents. Outside them, "the coordination costs typically exceed the benefits."
  - **Context protection:** a subtask generates a lot of mostly irrelevant output, and only a short summary comes back.
  - **Parallelization:** broad search or research. "The primary benefit of parallelization is thoroughness, not speed."
  - **Specialization:** too many tools (15–20+), system prompts that conflict, or deep domain context.
- **[documented]** A2 reports that a lead Opus 4 agent with Sonnet 4 subagents beat a single Opus 4 agent by 90.2% on breadth-first research. Token use alone explained 80% of performance variance on BrowseComp. In other words, multi-agent mostly works by spending more tokens in parallel, separate contexts.
- **[documented]** P2 found that multi-agent gains depend on the task. Results ranged from +80.8% (centralized, decomposable financial reasoning) to −70.0% (sequential planning). On the sequential planning task, every multi-agent variant lost: centralized −50.3%, decentralized −41.5%, hybrid −39.1%, independent −70.0%. "No single architecture dominates."
- **[documented]** Above roughly 45% single-agent accuracy, adding coordination gave negative returns (P2, "capability saturation"). Tool-heavy tasks carried higher multi-agent overhead (P2).

## 2. When it hurts

- **[documented]** Multi-agent is a poor fit for tasks where agents need shared context or depend on each other heavily. Coding has fewer parallelizable parts than research (A2).
- **[documented]** K1's counterpoint rests on two principles:
  1. "Share context, and share full agent traces, not just individual messages."
  2. "Actions carry implicit decisions, and conflicting decisions carry bad results."

  K1's example: two parallel subagents built mismatched parts of a Flappy Bird clone. K1's default is a "single-threaded linear agent." Subagents are acceptable when they answer a well-defined question, not when they write in parallel with the main agent.
- **[documented]** Splitting work by role (planner, implementer, tester, reviewer) is "often counterproductive." It causes a "telephone game" in which information degrades at each handoff. In one Anthropic experiment, subagents spent more tokens coordinating than working (A4).
- **[documented]** Claude Code advises keeping work in the main conversation when it needs iterative back-and-forth, when phases share a lot of context, or when it is latency-sensitive. A fresh subagent has to rebuild context first (C1). Agent teams suit independent work. For sequential tasks, same-file edits or work with many dependencies, a single session or subagents is better (C2).

## 3. Token cost

- **[documented]** Agents use about 4× the tokens of chat, and multi-agent systems about 15× (A2). Multi-agent uses 3–10× more than single-agent for equivalent tasks, from duplicated context, messages between agents, and summaries at handoffs (A4).
- **[documented]** Multi-agent is only economical where the task is valuable enough to pay for the extra performance (A2).
- **[documented]** In A5, a full planner/generator/evaluator harness cost over 20× a solo run ($200 vs $9). Output quality was much better.
- **[documented]** Subagents spend their own tokens against the same usage limits. Agent-team cost scales linearly with the number of teammates (C1, C2).
- **[inferred]** On a subscription, tokens show up as quota (#7's ceiling). Every delegation spends the principal's 5-hour and weekly budget, so ea should delegate when the work is valuable, not by reflex.

## 4. Decomposition

- **[documented]** Split by context boundaries, not by type of work. Good boundaries are independent research paths, components with clean interfaces, and blackbox verification. Keep tightly coupled parts and sequential phases of the same work together (A4).
- **[documented]** A2's lead agent scales effort to the query:
  - Simple fact-finding: 1 agent, 3–10 tool calls.
  - Comparisons: 2–4 subagents.
  - Complex research: 10+ subagents with clearly divided responsibilities.

  These rules were embedded in the prompt because early versions spawned 50 subagents for simple queries.
- **[documented]** Size tasks as self-contained units with a clear deliverable. A task that is too small costs more to coordinate than it saves. One that is too large runs too long without check-ins. Start with 3–5 teammates; "three focused teammates often outperform five scattered ones" (C2).

## 5. Handoff and result formats

- **[documented]** Each worker needs "an objective, an output format, guidance on the tools and sources to use, and clear task boundaries." Vague briefs caused duplicate work in A2's system.
- **[documented]** Subagents return "a condensed, distilled summary (often 1,000–2,000 tokens)" (A3). A4 cites summaries of 50–100 tokens for context-protection subtasks.
- **[documented]** Workers can write outputs to external storage, such as artifacts or a filesystem, and return lightweight references. This avoids the "game of telephone" and cuts token overhead (A2). A5's agents communicated through files.
- **[documented]** Neither subagents nor teammates inherit the lead's conversation history. They get their own system prompt, CLAUDE.md and the spawn prompt, so the brief has to carry the context (C1, C2).
- **[documented]** K1 argues the reverse: pass full traces, because summaries drop implicit decisions. Its compression-model alternative is "hard to get right."
- **[inferred]** The two views agree in practice. Pass little to workers whose job is independent: pointers plus a tight brief. Do not split work whose decisions must stay consistent.

## 6. Checking a worker's result before trusting it

- **[documented]** "Agents reliably skew positive when grading their own work." Separating the doer from the judge "proves to be a strong lever," and a standalone evaluator is easier to tune toward skepticism (A5).
- **[documented]** A verification subagent checks output against explicit criteria and needs little history. Its main failure mode is the "early victory problem," where it runs a few checks and declares success. Mitigations are concrete criteria, comprehensive and negative tests, and explicit "MUST run the complete suite" instructions. With a strong orchestrator, a separate verifier is often unnecessary (A4).
- **[documented]** P2's descriptive trace-level error amplification:
  - independent agents: 17.2×
  - decentralized: 7.8×
  - hybrid: 5.1×
  - centralized: 4.4×

  "Architectures without centralized verification tend to propagate errors more." The orchestrator is also a bottleneck (P2).
- **[documented]** P1's taxonomy of 14 failure modes groups them into three classes: system design issues, misalignment between agents, and task verification. Its point is that gains on benchmarks are often minimal and the failures need design fixes, not just better models.
- **[documented]** A2 graded outputs with an LLM judge (0.0–1.0 plus pass/fail) on factual accuracy, citation accuracy, completeness, source quality and tool efficiency. It started from about 20 queries. Human testing still caught biases the judge missed.
- **[documented]** Claude Code offers hooks for quality gates on team work. `TaskCompleted` and `TeammateIdle` can exit 2 to block completion and send feedback (C2).

## 7. Shared vs separate context

- **[documented]** Separate context is the point of subagents: it keeps verbose work out of the lead and gives a "clear separation of concerns" (A3, C1). Many subagents returning detailed results still fill the main context (C1).
- **[documented]** In agent teams, teammates have fully independent contexts, a shared task list with file-locked claims, and direct messaging (C2). Teams are experimental and are not spawned under `-p` or the Agent SDK. They have no nesting, no resume of in-process teammates, task status that lags, and leads that stop early (C2).
- **[documented]** Subagents can nest up to 3 levels by default (`CLAUDE_CODE_MAX_SUBAGENT_SPAWN_DEPTH`). The default limit is 20 concurrent subagents. A resumed subagent keeps its history through `SendMessage` (C1).

## 8. Failure modes, consolidated

| Failure | Source | Guard |
|---|---|---|
| Overspawning (50 subagents for a simple query) | A2 | Effort-scaling rules in the lead's prompt, plus caps |
| Duplicate or overlapping work from vague briefs | A2 | Brief with objective, format, tools, boundaries |
| Conflicting implicit decisions between parallel writers | K1, C2 | One writer per artifact; no parallel edits to the same thing |
| Telephone-game degradation in role pipelines | A4 | Split by context, not by role |
| Self-grading optimism, early victory | A5, A4 | Separate skeptical checker with concrete criteria |
| Unchecked errors amplifying across independent agents | P2 | Central verification before results are trusted |
| Synchronous lead stalls on its slowest worker | A2 | Async workers; the lead keeps going |
| Agents distracting each other with excess updates | A2 | Messages only on completion or blockers |
| Endless search for nonexistent sources | A2 | Budget and stop conditions in the brief |
| Workers or lead stopping early; task status lagging | C2 | Watchdog that checks real state, not the claimed status |
| Coordination overhead exceeding gains on sequential work | P2, A4 | Keep sequential work in one agent |

## 9. What this means for ea

- **[inferred]** The workforce maps cleanly onto the pattern the sources favour. Agents split by area, so each owns a distinct context and memory. That is context-centric decomposition (A4), not role-centric. Don't add role-pipeline agents (planner, doer, reviewer) as workforce members.
- **[inferred]** The Assistant is a central orchestrator. P2's best error containment came from centralized verification (4.4× vs 17.2×). So workforce agents report to the Assistant, or to ea's ledger, rather than freely to each other. Peer chatter between agents should be the exception.
- **[inferred]** Make handoffs structured and by reference. A delegation is a ledger task carrying objective, output format, tools and boundaries (A2), plus goal ancestry (#4). The result is a compact summary plus pointers into the agent's store (A2, A3), written through the `ea` CLI.
- **[inferred]** Results that leave the house (sends, purchases, public posts) need a check step by something other than the doer, against concrete criteria (A4, A5), and the principal's approval where #6 says so. Internal, read-only results can be trusted with a light check.
- **[inferred]** Only one writer may touch a given thing at a time (K1, C2). Two agents or subagents shouldn't edit the same record or file in parallel, and the ledger's atomic claim (#4) enforces this.
- **[inferred]** Use subagents for context protection and breadth: research, reading, summarizing, checking. This is the K1-safe use, answering well-defined questions. The session keeps talking (map preference). Keep iterative, back-and-forth work with the principal in the session itself (C1).
- **[inferred]** Don't build on Claude Code agent teams. They are experimental, don't run under `-p` or the SDK (which #7 picked for workers), and can't resume. Borrow their ideas instead (file-locked task claim, completion hooks as gates) in ea's own ledger.
- **[inferred]** Put guardrails in the brief and the host: effort-scaling guidance, a delegation hop limit (subagent nesting depth set low), per-task budgets and stop conditions, and a non-LLM watchdog that checks real state (#4). Every delegation costs subscription quota, so delegate valuable work, not by reflex (A2, A4).
