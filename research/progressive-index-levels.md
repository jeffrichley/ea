# Research: generating progressive-disclosure index levels

Ticket: jeffrichley/ea#26. Map: jeffrichley/ea#1. Context: resolution of #12 (item 11). Gathered 2026-12-02.

**Question.** How do we rank and summarize L0 (SessionStart table of contents) and L1 (`about` card) cheaply, without an LLM call on every write, and keep them fresh? How do claude-mem, Letta, Mem0, beads and Karpathy-style indexes do it?

**Short answer.** Compute L0 and L1 at read time with plain SQL over the store. Nothing is generated or cached at write time, so nothing can go stale. The only agent-written text is a one-line `gist` on entities and documents and a short `title` on other items, written as part of the write the agent is already making (no extra model call). Rank with a small, explainable score: power-law recency of write/confirm dates (claude-mem's ACT-R scheme), plus link degree, plus due-date urgency, plus an explicit pin. Do not count reads as signal. Give every level a character budget enforced in code, and test it.

---

## 1. How the reference systems do it

### claude-mem (SQLite + FTS5, Claude Code hooks)

- **Index shape.** SessionStart injects "a compact index" grouped by date then file path; each row has ID, time, type icon, title, token count; it ends with a pointer to the search tools ([progressive-disclosure doc](https://docs.claude-mem.ai/progressive-disclosure)). Budget guidance: "Start with ~1,000 tokens of index"; the doc's example is 50 observations at ~800 tokens. Layer costs: search ~50-100 tokens per result; full details ~155 tokens in its example; raw tool uses up to 64 KB per row, "by far the most expensive layer".
- **Selection is recency, with opt-in reinforcement.** Default `CLAUDE_MEM_CONTEXT_OBSERVATIONS=50`. `CLAUDE_MEM_REINFORCE_ALPHA` defaults to `0`: "the most recent observations are kept"; above 0, "re-confirmed observations can rank into the window" ([configuration](https://docs.claude-mem.ai/configuration)). The docs call relevance ranking and adaptive size future work.
- **The ranking code is small and embedding-free.** From `src/services/reinforcement/rank.ts` at commit 09f100c ([repo](https://github.com/thedotmack/claude-mem)): `score = ln(1 + age_created^-d + ALPHA * Σ age_reinforcement^-d)`, d = 0.5 (ACT-R, Anderson & Schooler), ages in whole days clamped to >= 1. Each row keeps at most 10 reinforcement dates (FIFO), at most one per day. Candidate pool = 5x the final count, capped at 500, ranked in JS. The newest row always stays first. Its test seeds a 40-day-old "durable fact" re-confirmed on 5 later days and shows it climbing into a 4-row window.
- **Summaries are LLM-generated, asynchronously.** PostToolUse only enqueues the tool call (`observation_queue`) and returns; a worker processes it. The Stop hook sends the session to the Claude Agent SDK for a summary stored in `session_summaries`; SessionStart reads recent summaries ([hooks architecture](https://github.com/thedotmack/claude-mem/blob/main/docs/public/hooks-architecture.mdx)). That is the LLM-per-write cost that ea decided against in #12 (item 5).
- **Resume is not re-injected.** "Continue and resume restore the existing conversation without printing or injecting a new timeline, preserving its prompt cache" (same doc). The context hook runs on startup, clear and compact.

### Letta (core memory blocks, MemFS)

- **Blocks are agent-written, size-limited, always in context.** Each block has `label`, `description`, `value`, `limit` (characters); they are prepended to the prompt in `<memory_blocks>`; the agent edits them with memory tools; the description "is the main information used by the agent to determine how to read and write to that block"; examples use limits of 4000-5000 chars; API writes replace the whole value, and concurrent writes are last-write-wins ([memory blocks](https://docs.letta.com/guides/agents/memory-blocks)). The page does not say what happens at the limit.
- **MemFS (Letta Code).** Files at the memory root are in the system prompt every turn; "directories with their own `MEMORY.md` index stay out of context until they are needed" ([memfs](https://docs.letta.com/concepts/memfs)). That is progressive disclosure by file layout. Each memory file has `name` and `description` frontmatter.
- **Consolidation is background, LLM-driven.** "Dreaming" runs background subagents to "review recent conversations, consolidate useful lessons, and update memory", after N agent steps or on compaction ([Letta Code memory](https://docs.letta.com/letta-code/memory)). Sleep-time agents update shared blocks during idle periods ([blog](https://www.letta.com/blog/memory-blocks)).
- **Lesson.** Letta's always-in-context text is written by the agent (or a background agent), under a hard size cap, and a description tells the writer what belongs. It is not computed.

### Mem0 (v3)

Retrieval fuses three normalized signals: semantic, BM25, and an entity-match boost ("boosting memories that share entities with the query"); BM25 and entity scores only boost, they add no candidates. Extraction is "ADD-only", one LLM call per write. No summaries are documented; defaults `top_k` 20, `threshold` 0.1 ([v2 to v3 migration](https://docs.mem0.ai/migration/oss-v2-to-v3)). It has no session-start index at all; it is query-time only. Relevant only as a ranking-signal precedent (entities as a signal).

### beads

`bd prime` prints "agent workflow context and persistent memories" (memories stored via `bd remember`). `bd ready` lists "tasks with no open blockers", computed from dependency edges, not stored. Compaction is "Semantic 'memory decay' summarizes old closed tasks to save context window." The README gives no size budget, no priority ordering rule and no summarization method ([README](https://github.com/gastownhall/beads)). Useful as precedent that "what is takeable now" is a derived query and that old closed items get summarized later, not at write time.

### Karpathy LLM-wiki

`index.md` is "a catalog of everything in the wiki", one link + one-line summary per page, by category; the LLM updates it "on every ingest" and reads it first when answering; "works surprisingly well at moderate scale (~100 sources, ~hundreds of pages)"; "as the wiki grows you want proper search". Lint is periodic: contradictions, stale claims, orphans, missing cross-references ([gist](https://gist.github.com/karpathy/442a6bf555914893e9891c11519de94f)). Same pattern as ea's gist: a one-line summary written when the item is written, by the writer. Its weakness (a hand-maintained index drifts) is exactly what computing at read time avoids; see the diagnosis in `research/second-brains-and-memory.md` (issue #5).

### Ranking precedent: Generative Agents

Retrieval score = recency (exponential decay, 0.995 per game hour since last retrieval) + importance (LLM-rated 1-10 **at write time**) + relevance (embedding cosine), each min-max normalized, all weights 1; reflection fires when recent importance sums past 150 ([Park et al., arXiv 2304.03442](https://arxiv.org/abs/2304.03442), v2 HTML). Note its recency counts *retrievals*, which is the self-reinforcing loop claude-mem avoids by counting re-confirmations. Importance-at-write needs a model call, so ea should substitute structural signals (links, due dates, pins).

### Hard limit from Claude Code

Hook output (`additionalContext`, `systemMessage`, plain stdout) is capped at 10,000 characters per string. Over the cap, Claude Code saves it to a file and passes "the file path and a preview of up to the first 2,000 characters"; it "doesn't ask Claude to read the file", so "keep anything Claude must always see within the cap." SessionStart matchers: `startup`, `resume`, `clear`, `compact`, `fork` ([hooks reference](https://code.claude.com/docs/en/hooks)). So an L0 over 10K degrades to a 2K preview; this fits the ea #2 finding of identity cut off by size limits.

### SQLite building blocks

FTS5 `bm25()` returns lower-is-better scores; accepts per-column weights (`bm25(t, 10.0, 5.0)`); `snippet()` extracts a fragment of at most 64 tokens; external-content tables stay in sync by triggers, and `'rebuild'` repairs drift ([fts5](https://www.sqlite.org/fts5.html)). That covers L3 ranking and result snippets with no extra machinery.

---

## 2. Findings

1. **Nobody computes always-in-context text from a model on each write cheaply; they pick one of two models.** (a) LLM compression, async or batched (claude-mem observer and session summaries, Mem0 extraction, Letta dreaming, beads decay); (b) the writer authors the summary line at write time (Karpathy index, Letta blocks, Letta file descriptions). ea's #12 decisions already rule out (a) for v1 and require explicit agent writes, which is (b).
2. **Selection in the one system with a published rank function (claude-mem) is recency plus optional reinforcement, with no embeddings.** The default is still plain recency. A decay-by-age score over a short date list is cheap, explainable and testable.
3. **Budgets are small and fixed.** claude-mem ~1,000 tokens (~4K chars) for the index; Letta blocks 4-5K chars each. ea's ~3K chars sits at the low end; the 10K hook cap is the only hard ceiling.
4. **Derived views can be computed at read time at ea's scale.** claude-mem ranks a pool of up to 500 candidates in JS on every SessionStart. An agent store is far smaller than that pool bound in rows touched per query; I did not benchmark this, and the claim rests on the bound, not a measurement.
5. **Resume should probably not regenerate L0.** claude-mem skips injection on resume to preserve the prompt cache; the hook does fire on resume, so the choice is ours.

---

## 3. Recommendation for ea v1

### Principle

L0 and L1 are **queries, not documents**. They are computed from the store when asked; no write maintains them; no LLM runs. Agent-written text is limited to short labels supplied inside the write itself.

### Agent-written vs computed

| Text | Source | Why |
|---|---|---|
| Entity `gist`, document `gist` (<= 140 chars) | **Agent, required at create** | The writer knows what it is; zero extra cost; same field #12 item 3 already requires for documents; Karpathy/Letta pattern. |
| Item `title` (<= 80 chars) for facts, commitments, notes | **Agent, required** (CLI may truncate the first line as a fallback) | Gives L0/L1 one-line rows without summarizing. |
| Kind `description` | Agent at `ea kind create` (already in #12 item 10) | Doubles as the L0 line for the kind. |
| Counts, due lists, top entities, link groups, recent activity, stale flags | **Computed** | Cannot drift. |
| Rewriting a stale `gist` | **Weekly hygiene job** (#12 item 9): flag as a review item when an entity has facts newer than its gist | Same slot as beads decay / Letta dreaming, but batched, off the write path, and agent-owned. |

Show the gist's age on the L1 card (like #12 item 8b for facts) so a stale label is visible, not silent.

### L0 (SessionStart, startup/clear/compact; skip on resume)

Target 3,000 chars, **hard cap 4,000 enforced in code** with a test; the platform cap is 10,000 and anything over becomes a 2K preview. Fixed sections, each with a budget and a drop-last-first order if over:

| Section | Budget | Content and order |
|---|---|---|
| Header + next-level commands | ~400 | store name, date, `ea about <entity>`, `ea show <id>`, `ea find <q>`, `ea timeline`. Always first, never cut. |
| Commitments | ~900 | open and overdue, then due in 7 days; sorted by `due`; max ~8 rows of `id · due · title`; "+N more, `ea find --due 7d`" if truncated. |
| Kinds | ~500 | `kind (count)` plus the kind description truncated to ~40 chars; ordered by recent activity then count; max ~12, rest as "+N more kinds". |
| Top entities | ~1,000 | name, kind, gist truncated to ~60 chars; max ~15. |
| Changed since last session | ~200 | counts only ("3 new, 1 superseded"), pointing to `ea timeline --since`. Optional. |

Each row carries the id the next level needs. Truncate on whole rows, never mid-row.

### Entity ranking (top entities, and `find` tie-breaks)

```
score = ln(1 + Σ_{d in last 10 write/confirm days} age_d^-0.5)   -- claude-mem/ACT-R shape
      + a * ln(1 + live_links)                                   -- structural importance
      + b * [has open commitment due <= 14d or overdue]          -- urgency
      + pinned ? large : 0                                       -- explicit principal/agent choice
```

- **Recency/frequency in one term**, as claude-mem does: each fact write, confirm or supersede on or about the entity is a dated "presentation"; keep the last ~10 distinct days per entity (FIFO, one per day) or compute from `last_confirmed`/created dates in the fact table. Ages are whole days clamped to >= 1.
- **Count writes and confirms, not reads.** Letting `about`/`show` raise the score makes whatever got looked at first stay on top. Generative Agents' recency-of-retrieval has that loop; claude-mem's reinforcement avoids it.
- **Links** give a cheap PageRank-ish prior: live edge count (excluding superseded edges and closed commitments). Log-damped so a hub does not crowd out everything.
- **Due dates** are a boost, not a section substitute: commitments are already their own L0 section, so urgency here only lifts the entity the commitment is about.
- **Exclude** entities whose facts are all past `valid_to` or untouched >90 days with no open commitments (they appear in L3, not L0).
- Start with a=1, b=2, pin=10; treat them as tunables, not findings. No published source gives weights for this mix; tune against the eval set below.
- **Compute at read**: one SQL pass over entity/fact/edge tables, rank in the CLI. Keep an `entity_touch(entity_id, days_json)` column or table only if profiling shows the query is slow. If cached, update it inside the same transaction as the write (cheap integer/date ops, no model).

### L1 `ea about <entity>` card

Budget ~1,500 chars default, `--full` to lift. Computed, in this order: header (id, kind, aliases, gist + gist age); current facts (valid only, by `last_confirmed` desc, `id · age · title`, max ~8); open commitments; linked entities grouped by edge type with counts and top 3 names each; last ~5 timeline entries; stale/flag notes. Every row has an id for `show`; overflow ends with the exact command for the rest (`ea find --about <id>`).

### L2 `ea show <id>`

Full item: body, fields, source, `supersedes`/`superseded_by` chain, `last_confirmed`. No budget by default; cap the body at ~4K chars with a `--full` flag so a huge note cannot flood context by accident (claude-mem's most expensive layer is its raw one, up to 64 KB).

### L3 `ea find` / `ea timeline`

FTS5 with `bm25()` and per-column weights (title and entity-name columns heavier than body), `snippet()` for the row text, then the same recency/link boost as a tie-break. One line per hit (~150 chars incl. id), default 10 hits (claude-mem: 50-100 tokens per result; Mem0 default top_k 20). `timeline` is a date-ordered listing for an entity or kind, same row format. Keep external-content FTS tables in sync with triggers; run `'rebuild'` in the weekly hygiene job as a drift check.

### Freshness

- Computed parts are fresh by construction: they read current rows, `valid_to`, supersede links.
- Only `gist`/`title` can go stale. Mitigation: age shown on every card; hygiene job lists entities whose newest fact post-dates the gist; `ea about` prints "gist older than newest fact" inline.
- PreCompact and worker-session-end prompts (#12 item 5) are the moment to update a gist; no extra mechanism.
- L0 is regenerated on startup, clear and compact. Skip it on resume (the conversation already has it; avoids breaking the prompt cache). Revisit if a long-lived chat session's L0 gets old: a periodic re-inject is a separate decision.

### Tests to write (no model needed)

1. L0 output <= 4,000 chars for stores of 0, 1, 1,000, 50,000 rows and a store with 200 kinds (budget enforcement and truncation markers).
2. Ranking: a 40-day-old entity re-confirmed on five later days outranks a one-off from yesterday only when links/confirms warrant; reads do not change rank.
3. Determinism: same store state gives the same L0 byte-for-byte (cache-friendly).
4. Every L0/L1 row's id resolves in `show`.

---

## 4. Open questions

- **Weights.** a, b and pin are guesses. Build the 30-50 query eval already proposed in the graph-memory research (#25) and add "was the right entity in L0?" checks. No published benchmark covers session-start index quality; claude-mem's repo has unit tests for selection but I found no recall evaluation.
- **Do reads count?** Recommended no. Could add a weak, separately capped read signal if agents ignore entities that never surface.
- **Per-kind quotas in L0.** A store dominated by one kind (e.g. 400 `bill`s) could crowd out the rest. A per-kind cap (say 5 of the top 15) is cheap but untested here.
- **Is a required `gist` too much friction?** Fallback is a truncated first line; the CLI can warn on that fallback. Decide after trying it on real writes.
- **Hard cap or truncating preview.** 4K hard cap is my choice; the platform gives 10K.
- **Delta since last session.** Needs a per-session "last seen" marker; claude-mem keeps session summaries for this. Defer unless sessions routinely miss changes.
- **Semantic signals** (embeddings in ranking): out of scope; follows the graph-memory research's rule of adding only if FTS recall fails.
- **Not verified.** Letta page content on what happens at a block's limit, how compaction treats blocks, and MemFS size limits was not in the docs fetched. Beads' priority ordering and compaction mechanism are undocumented in the README. Generative Agents details come from the arXiv HTML; I did not read the full PDF (too large to fetch).

## Sources

- claude-mem: https://docs.claude-mem.ai/progressive-disclosure ; https://docs.claude-mem.ai/configuration ; repo at 09f100c, `src/services/reinforcement/{rank,strength}.ts`, `tests/context/reinforcement-selection.test.ts`, `docs/public/hooks-architecture.mdx` : https://github.com/thedotmack/claude-mem
- Letta: https://docs.letta.com/guides/agents/memory-blocks ; https://docs.letta.com/concepts/memfs ; https://docs.letta.com/letta-code/memory ; https://www.letta.com/blog/memory-blocks
- Mem0 v3 migration: https://docs.mem0.ai/migration/oss-v2-to-v3
- beads: https://github.com/gastownhall/beads
- Karpathy LLM wiki: https://gist.github.com/karpathy/442a6bf555914893e9891c11519de94f
- Park et al., Generative Agents: https://arxiv.org/abs/2304.03442
- Claude Code hooks: https://code.claude.com/docs/en/hooks
- SQLite FTS5: https://www.sqlite.org/fts5.html
- Prior ea research: `research/second-brains-and-memory.md` (branch `research/second-brains-and-memory`), `research/graph-memory-stores.md` (366e156)
