# Research: second brains and agent memory

Ticket: jeffrichley/ea#5. Map: jeffrichley/ea#1. Gathered 2026-12-02.

**Question.** How do popular second-brain and agent-memory systems store and retrieve knowledge, and what works best for an **agent** (in practice, Claude Code **sessions**) that must not get confused or miss things, when several sessions share one agent's memory?

**Short answer.** Make a local structured store the source of truth, reached only through a CLI: SQLite in WAL mode, with FTS5 for search and an append-only event log. Generate a small, bounded index from that store and inject it at session start. Keep markdown only for things people read: the agent's identity and playbooks, plus generated views. Leave out vector and graph memory services for v1. They add servers, embedding models and LLM calls on every write, and they don't fix what is going wrong today, which is stale and duplicated hand-maintained indexes and memory that gets silently cut off.

---

## 1. What's going wrong today (the old system's assistant, observed 2026-12-02)

The old assistant's memory is a markdown vault of roughly 1,600 files with a hand-kept index file. The index shows the problems itself: a warning that its own update dates aren't maintained, one row listed twice with different wording, and a job list that had drifted to show under a third of the active jobs before it was removed.

The assistant has already started moving tracked items to per-record files written and queried only through a small CLI.

Claude Code has a hard ceiling here too. Auto memory loads only "the first 200 lines or 25KB of `MEMORY.md`, whichever comes first … everything past the limit is dropped on the next load". It also advises keeping CLAUDE.md files "under 200 lines … Longer files consume more context and reduce adherence" ([Claude Code memory docs](https://code.claude.com/docs/en/memory)). An index that grows past that limit loses entries without any warning to the reader, which is one way the agent "misses things".

**Diagnosis.** The failures come from hand-maintained derived data: indexes, registries and dates kept in sync by an LLM's diligence. They are not caused by markdown's syntax. The cure is to make derived views *generated* from a single source of truth, so they cannot drift.

## 2. The landscape

Star counts are from the GitHub API on 2026-12-02. They show popularity, not quality.

### A. Markdown vaults (LLM-maintained wiki)

| Project | Stars | Storage | Retrieval |
|---|---|---|---|
| Karpathy "LLM Wiki" ([gist](https://gist.github.com/karpathy/442a6bf555914893e9891c11519de94f)) | n/a (a pattern, not code) | Raw sources (immutable) + LLM-owned wiki of `.md` + a schema doc (CLAUDE.md) | LLM reads `index.md` first, then drills in; `log.md` append-only; periodic "lint" for contradictions, stale claims, orphans |
| [coleam00/claude-memory-compiler](https://github.com/coleam00/claude-memory-compiler) | 1.3k, last push 2026-04 | SessionEnd/PreCompact hooks → Agent SDK extracts to `daily/YYYY-MM-DD.md` → compiled into `knowledge/concepts/` | SessionStart hook injects the index; "no vector database, no embeddings, just markdown"; `lint.py` with 7 health checks |
| [basicmachines-co/basic-memory](https://github.com/basicmachines-co/basic-memory) | 4.8k, AGPL-3.0 | Markdown files with a light grammar (frontmatter, `- [category] observation`, `- relation [[Target]]`) **plus a local SQLite index** | MCP + CLI (`--json`); hybrid FTS + vector (FastEmbed) on SQLite; schema infer/validate/diff |
| [tobi/qmd](https://github.com/tobi/qmd) | 31.8k | Your markdown | Local CLI + MCP search: BM25 + vector + LLM rerank, on device |

Karpathy says index-first retrieval "works surprisingly well at moderate scale (~100 sources, ~hundreds of pages)", and suggests a search CLI such as qmd as the wiki grows. claude-memory-compiler says RAG "becomes necessary at ~2,000+ articles when the index exceeds the context window". That is its own claim, not a measured one. The old assistant's ~1,600 files are already near that point.

Basic Memory is the most relevant design in this group. It keeps markdown as the source of truth with a parseable structure and puts a **SQLite index** behind it, reached through tools/CLI with `--json`. Even the markdown-first camp ends up putting a database behind the files.

**Lesson.** The vault pattern works when the LLM *maintains* it with disciplined workflows (ingest, query, lint) and a schema doc. Its weak points are the ones the old assistant shows: hand-kept indexes drift, and nothing enforces structure.

### B. Structured stores behind a CLI

| Project | Stars | Storage | Notes |
|---|---|---|---|
| [MCP reference memory server](https://github.com/modelcontextprotocol/servers/tree/main/src/memory) | (in 92k monorepo) | One `memory.jsonl` knowledge graph: entities, relations, observations | Each write rewrites the graph under an exclusive `<file>.lock`; "writes from different processes take turns and none is lost"; atomic save. The cost grows with graph size ([README](https://github.com/modelcontextprotocol/servers/blob/main/src/memory/README.md), `index.ts`) |
| [gastownhall/beads](https://github.com/gastownhall/beads) (`bd`, Steve Yegge) | 29.3k, MIT | Dolt (versioned SQL). Embedded mode = "single writer"; server mode "for multiple concurrent writers" | Pitches itself as "replaces messy markdown plans with a dependency-aware graph". JSON output, hash IDs (`bd-a1b2`) "prevent merge collisions in multi-agent" work; atomic `--claim`; `bd prime` injects context; `bd remember` stores durable facts; "compaction" summarizes old closed items. `issues.jsonl` is "an export … not the source of truth" |
| [thedotmack/claude-mem](https://github.com/thedotmack/claude-mem) | 121k (most-starred here) | Local worker; **SQLite + FTS5**, Chroma for vectors ([README links](https://docs.claude-mem.ai/architecture/database)) | Claude Code hooks (SessionStart … SessionEnd) send tool calls to an observer agent that writes "observations"; the next session gets "a compact index … fetches full details only when it needs them" (progressive disclosure); every observation has a citable ID |

**Lesson.** The two most popular Claude Code-specific memory projects, claude-mem (121k) and beads (29k), both use **a database behind a CLI or worker, injecting a compact index at session start and fetching details on demand**. Beads explicitly moved its source of truth *off* JSONL into a database and kept JSONL as an export. The MCP server shows that JSONL with whole-file rewrites and a lock file is correct but gets slower as it grows.

### C. Vector and extraction memory services

| Project | Stars | Model |
|---|---|---|
| [mem0ai/mem0](https://github.com/mem0ai/mem0) | 69.9k, Apache-2.0 | An LLM extracts "memories" from conversations; vectors (default OpenAI `text-embedding-3-small`); April 2026 algorithm is "single-pass ADD-only extraction … nothing is overwritten" with semantic + BM25 + entity retrieval fused. Claims LoCoMo 92.5 / LongMemEval 94.4, but "scores reflect Mem0's managed platform, which includes proprietary optimizations not available in the open-source SDK" |
| [supermemoryai/supermemory](https://github.com/supermemoryai/supermemory) | 32.0k | Memory API/engine, hosted or local |
| [topoteretes/cognee](https://github.com/topoteretes/cognee) | 33.8k | Memory platform combining graph and vector |

**Lesson.** These are built for apps with many end users (`user_id` scoping). Memory is opaque to the principal, each write costs an LLM call, and benchmark figures come from the vendor. Mem0's own move to ADD-only, never-overwrite storage agrees with the append-only event log recommended here.

### D. Graph and temporal memory

| Project | Stars | Model |
|---|---|---|
| [getzep/graphiti](https://github.com/getzep/graphiti) (Zep's OSS core) | 33.2k | Temporal context graph: entities, facts as edges "with temporal validity windows", **episodes** as provenance. "When information changes, old facts are invalidated — not deleted." Hybrid semantic + BM25 + graph traversal. Needs Neo4j/FalkorDB/Neptune (or embedded "Relate") + an LLM + embedder (OpenAI by default) |
| Zep paper ([arXiv 2501.13956](https://arxiv.org/abs/2501.13956)) | — | Abstract claims DMR 94.8% vs MemGPT 93.4%, and on LongMemEval "accuracy improvements of up to 18.5%" with "response latency [reduced] by 90%" |
| [letta-ai/letta](https://github.com/letta-ai/letta) (ex-MemGPT) | 25.6k (the V1 server is archived; work moved to `letta-code`, 4.0k) | **Memory blocks**: labeled, size-limited sections that always sit in context; the agent edits them with tools. Blocks can be shared between agents, but "the last write wins and overwrites all earlier changes" ([docs](https://docs.letta.com/guides/agents/memory-blocks)) |

**Lesson.** Two ideas are worth borrowing without the infrastructure:
1. **Bi-temporal facts with provenance** (Graphiti). Each fact has `valid_from`/`invalid_at` and a source episode. Facts are superseded, never edited in place. This prevents the "stale claim nobody noticed" failure.
2. **Bounded, always-in-context core blocks** (Letta). These are small, labeled and size-limited. Letta's shared blocks are last-write-wins, which is a warning for ea: whole-value overwrites by concurrent sessions lose data.

## 3. Comparison against ea's needs

Ratings are my judgement, drawn from the sources above.

| | Reliability (won't confuse or miss) | Simplicity | Portability (Linux/WSL + macOS, no servers) | Several sessions, one memory |
|---|---|---|---|---|
| Markdown vault, LLM-maintained | Low–medium: indexes drift, 200-line cutoff | High | High | Weak: concurrent file edits, no locking |
| Markdown + SQLite index (Basic Memory) | Medium–high | Medium | High | Medium: single files are still edited whole |
| JSONL + lock (MCP memory) | Medium: correct, slows as it grows, no query language | High | High | OK: lock serializes writers |
| **SQLite (WAL) + FTS5 behind a CLI** (claude-mem / beads-embedded pattern) | **High**: schema, constraints, generated views, queries | Medium | **High**: one file, stdlib in Python | **Good**: "readers do not block writers"; "only one writer at a time" ([sqlite.org/wal](https://www.sqlite.org/wal.html)) |
| Dolt (beads server mode) | High | Low–medium | Medium (extra binary/server) | Best (multi-writer, merge, sync) |
| Mem0 / vector service | Medium: fuzzy recall, opaque | Low | Low–medium (embedder, often a server) | Good (built for it) |
| Graphiti / Zep | High on temporal facts | Low | Low (graph DB + LLM + embedder) | Good |
| Letta blocks | Medium | Medium | Low (its own runtime, replaces the harness) | Last-write-wins |

Caveat on SQLite: "All processes using a database must be on the same host computer; WAL does not work over a network filesystem" ([sqlite.org/wal](https://www.sqlite.org/wal.html)). One install runs on one host, so this is fine. **Do not put the DB on a `/mnt/c` path from WSL or in a synced cloud folder.** Keep it on the native filesystem and back it up with `sqlite3 .backup` or a JSONL export.

## 4. Recommendation for ea v1

1. **Source of truth: one SQLite DB per agent** on the native filesystem, WAL mode, owned by an `ea` CLI. Sessions never edit it directly. They call the CLI, which gives `--json` output, atomic writes and short transactions, so several sessions can share safely.
2. **Append-only log plus current-state tables.** Every write is an event (`who/session, when, what, source`). Facts get `valid_from`/`superseded_by` (Graphiti's idea) instead of in-place edits, so nothing is silently lost and "what changed and why" can be answered. Mem0's ADD-only change points the same way.
3. **Typed records, not free prose:** facts/preferences, people, tasks/commitments (with blockers and claim, like beads `--claim`), decisions, journal/episodes. A `remember`/`recall`/`search` surface covers the long tail with FTS5. Embeddings are optional and can come later (Basic Memory and qmd show hybrid search layered on SQLite).
4. **Generated, bounded session-start context.** A SessionStart hook runs `ea prime` (as with beads `bd prime` and claude-mem's index) to print a compact summary well under Claude Code's 200-line / 25KB budget. Details come on demand via `ea show <id>`. Indexes are never hand-maintained.
5. **Markdown where humans author or read:** identity/soul, playbooks, CLAUDE.md schema doc, and read-only *rendered* views (for example a BOARD.md regenerated from the DB). Keep it Obsidian-browsable if the principal wants that, but views are outputs, never inputs.
6. **Lint as a scheduled job** (Karpathy, claude-memory-compiler): stale facts, contradictions, orphaned people/tasks, overdue commitments, reported back to the agent.
7. **Portability and backups:** a nightly JSONL export (diffable, greppable, git-able) plus `.backup` snapshots. Python stdlib `sqlite3` covers Linux, WSL and macOS with no server.
8. **Defer** Mem0, Graphiti/Zep, Letta and Dolt. Revisit Dolt only if installs on several machines need to sync one agent's memory, and a vector layer only if FTS recall measurably fails.

**Migration note (for the assistant's move).** The old assistant's tracker CLI is already this pattern in miniature. Its ~1,600 markdown files would be ingested once into typed records, keeping the original path as provenance, with lint flagging duplicates and stale entries.

## 5. Open questions for the map

- Should the CLI be the only write path (strongest guarantees), or may sessions also hand-edit the human-authored markdown such as playbooks and identity?
- Is there one DB per agent, or one per install with an `agent` column? (Shared **workforce** knowledge, such as facts about the principal, argues for an install-level store plus per-agent stores.)
- Should an LLM extraction pass (claude-mem/claude-memory-compiler style hooks) capture memories automatically, or should agents write explicitly via the CLI? Automatic capture recalls more but adds noise. A sensible default is to write explicitly, with an optional end-of-session "anything to remember?" hook.

## Sources

- Claude Code memory docs: https://code.claude.com/docs/en/memory
- Karpathy, "LLM Wiki" gist: https://gist.github.com/karpathy/442a6bf555914893e9891c11519de94f
- coleam00/claude-memory-compiler README: https://github.com/coleam00/claude-memory-compiler
- Basic Memory README: https://github.com/basicmachines-co/basic-memory
- tobi/qmd: https://github.com/tobi/qmd
- MCP memory server README and `src/memory/index.ts`: https://github.com/modelcontextprotocol/servers/tree/main/src/memory
- beads README: https://github.com/gastownhall/beads
- claude-mem README: https://github.com/thedotmack/claude-mem
- Mem0 README: https://github.com/mem0ai/mem0
- Graphiti README: https://github.com/getzep/graphiti; Zep paper: https://arxiv.org/abs/2501.13956
- Letta README: https://github.com/letta-ai/letta; memory blocks: https://docs.letta.com/guides/agents/memory-blocks
- SQLite WAL: https://www.sqlite.org/wal.html
- GitHub API star counts and push dates, 2026-12-02
- The old assistant's memory vault, read-only listing, 2026-12-02 (no credentials opened)
