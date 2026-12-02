# Graph and structured memory stores for agents

Resolves jeffrichley/ea#25. Researched 2026-12-02 from public primary sources only (repos, READMEs, official docs, arXiv papers). Stars, licenses and push dates come from the GitHub API on that date. Nothing was installed or run; footprint claims are from each project's own docs, and RAM figures were not published by any of them (marked "not stated"). Vendor benchmark numbers are labelled as such.

## Answer in brief

1. **Graph as store or as index?** Index. The evidence from the projects themselves points that way: Graphiti keeps raw episodes as ground truth and derives the graph from them; Basic Memory keeps markdown as truth and a SQLite index as derived; Mem0 removed its external graph store from open source in v3 and replaced it with entity links over a flat store (retrieval: semantic + BM25 + entity match). In none of these is the graph the thing you cannot lose.
2. **Does a single SQLite file get most of the benefit?** Yes for ea's scale and principal. The measurable gains in the literature come from (a) good keys and granularity, (b) temporal validity of facts, (c) entity linking, (d) hybrid keyword + semantic ranking. All four fit in SQLite (FTS5 bm25, an `entities`/`edges` table, `valid_from`/`valid_to`, recursive CTEs for multi-hop). What a graph database adds (Cypher, graph algorithms, community summaries) has no published evidence of mattering for a one-person assistant memory.
3. **Recommendation for ea v1:** keep the SQLite-per-agent plan. Add a light graph layer inside the same file: entity and edge tables, with facts that carry provenance and validity windows. Make an agent query it through `ea` CLI verbs that return compact results. Details at the end.

## Why this matters for the old vault

The old agent's 1,600-file vault confused the agent. #5 traced that to hand-maintained derived data (stale index, duplicates), not to markdown. Graph structure addresses a different problem (finding things by relationship), so it is worth adding only if it is built mechanically, never by hand.

## Projects

Footprint = what you must run, whether it needs an LLM or embedding call on write, RAM.

### Graphiti (Zep's open-source engine)
- **Repo:** getzep/graphiti, 33k stars, Apache-2.0, pushed 2026-12-02.
- **Model:** temporal context graph: entities, facts (edges) with validity windows (bi-temporal), episodes (raw input), communities. Every fact traces to its episodes. New facts invalidate contradicted ones; history is kept. (README)
- **Query:** hybrid semantic + BM25 + graph traversal, no LLM at read time.
- **Footprint:** graph DB required: Neo4j 5.26, FalkorDB (Docker, or embedded "falkordblite" on Python 3.12+), Neptune, or Relate (embedded, Python 3.11+, no server). LLM and embedder required on every write; defaults to OpenAI, works best with structured-output models. Default concurrency kept low to avoid provider 429s. RAM not stated.
- **Maintenance:** you operate ingestion, tenancy and the DB yourself (README says so). Embedded backends are newer additions.
- **Evidence:** Zep paper (arXiv 2501.13956): DMR 94.8% vs MemGPT 93.4%; LongMemEval_S (about 115k-token histories) gpt-4o 71.2% vs 60.2% full-context, gpt-4o-mini 63.8% vs 55.4%, with about 1.6k context tokens vs 115k and latency 2.6s vs 28.9s. Self-reported by the vendor.
- **Maturity:** high activity. The `getzep/zep` repo is now only examples for the hosted Zep Cloud product; I did not find a community edition there.

### Mem0
- **Repo:** mem0ai/mem0, 70k stars, Apache-2.0, pushed 2026-11-27.
- **Model (v3):** flat memories from single-pass ADD-only LLM extraction (nothing overwritten), entities extracted, embedded and linked across memories. Retrieval fuses semantic, BM25 and entity matching, plus time-aware ranking.
- **Graph mode:** the external graph store (`enable_graph`, `graph_store`) was **removed from open source** in v3; graph memory is now a built-in feature of the hosted Platform. (docs.mem0.ai migration guide oss-v2-to-v3)
- **Footprint:** LLM call per write; embedding model (default OpenAI text-embedding-3-small); vector store; optional self-hosted Docker server.
- **Evidence:** Mem0 paper (arXiv 2504.19413) on LoCoMo, LLM-judge score: Mem0 66.9, Mem0 with graph 68.4, Zep 66.0 (Mem0's measurement), best plain RAG about 61, full-context 72.9. So graph variant added about 1.5 to 2 points, and everything stayed below stuffing the whole history in context; the win is 91% lower p95 latency and over 90% fewer tokens. Zep disputes its number: its own rerun gives Zep 75.1 (blog.getzep.com, "Lies, damn lies, statistics"). Mem0's current README claims LoCoMo 92.5 and LongMemEval 94.4 on its managed platform, which it says includes proprietary optimizations not in open source. All vendor-reported.

### Cognee
- **Repo:** topoteretes/cognee, 34k stars, Apache-2.0, pushed 2026-12-02.
- **Model:** knowledge graph plus vector plus relational metadata, built by a `cognify` pipeline. `remember`/`recall` CLI.
- **Footprint:** defaults local: SQLite for metadata, LanceDB for vectors, Ladybug (embedded graph DB) for the graph. Can run with no LLM key using local GLiNER extraction and a local embedding model (downloaded on first use); with an LLM key, processing makes provider calls. Python 3.10-3.14. Can alternatively run the whole stack on Postgres. RAM not stated.
- **Evidence:** no independent retrieval numbers found in the primary docs I read.
- **Maintenance:** several moving stores even in the local setup; heavy for "light on the box" but closest to a full local graph memory.

### Letta (MemGPT)
- **Repo:** letta-ai/letta, 26k stars, Apache-2.0, pushed 2026-10-18. Source of the product now lives in letta-ai/letta-code (the old repo's README says so).
- **Model:** bounded in-context "core memory" blocks the agent edits, plus archival/recall stores and, in the current harness, files. Not a graph.
- **Evidence (most relevant to ea):** Letta's blog reports an agent on gpt-4o-mini scoring 74.0% on LoCoMo by searching plain files with ordinary file tools, above Mem0's reported 68.5% graph variant. Their conclusion: how the agent uses its tools matters more than the retrieval mechanism, and LoCoMo may not be very discriminating. First-party, but the method is simple and reproducible.

### Basic Memory
- **Repo:** basicmachines-co/basic-memory, 4.8k stars, **AGPL-3.0**, pushed 2026-12-02.
- **Model:** markdown notes with "observations" and wikilink "relations" form a traversable graph; markdown files are truth, a local SQLite index is derived. Optional hybrid FTS + vector (FastEmbed) search; Postgres optional. Exposed over MCP.
- **Footprint:** Python process (MCP server) with local SQLite; no LLM call on write (the agent writes the notes). Embedding model only if semantic search is on. RAM not stated.
- **Relevance:** it is the closest existing analogue to what the old vault was, with a generated index added. Note AGPL; ea would borrow ideas, not code. No benchmark numbers published in the README.

### LightRAG and Microsoft GraphRAG
- **LightRAG:** HKUDS/LightRAG, 41k stars, MIT. Entity/relation graph plus vectors, dual-level retrieval (paper arXiv 2410.05779). Needs LLM for extraction and an embedding model; default stores are in-memory (NetworkX, nano-vectordb) and the README says not for production; Postgres recommended. Changing the embedding model means re-indexing everything. Document-corpus oriented.
- **GraphRAG:** microsoft/graphrag, 37k stars, MIT. Entity graph plus community summaries via LLM. README warns indexing "can be an expensive operation" and that it is a demonstration, not an officially supported Microsoft offering. Batch indexing, built for static corpora, not an agent's incremental memory.
- Both target question-answering over large document sets, not an assistant's evolving facts about one person.

### Hindsight
- **Repo:** vectorize-io/hindsight (now Hindsight AI), 64k stars, MIT, pushed 2026-12-02.
- **Model:** retains facts, entities and relations; server with embedded Postgres (pg0), Docker or Python-embedded. Needs an LLM provider (25+ supported, local ones included).
- **Evidence:** claims state-of-the-art on LongMemEval; says reproduction by Virginia Tech and The Washington Post, other vendors' scores self-reported. I did not verify the numbers.

### Others noted
- **MemOS** (MemTensor, 12.6k stars, Apache-2.0) and **Supermemory** (32k, MIT): memory platforms; not examined in depth. **HippoRAG** (4.2k, MIT, NeurIPS 2024): graph + personalized PageRank retrieval, research code, needs an LLM at index time. **LangMem** (1.8k, MIT): in Mem0's table its p95 search latency was about 60s, so it is a poor fit for interactive use.
- **MCP reference memory server** (modelcontextprotocol/servers): JSONL knowledge graph (entities, relations, observations), rewritten whole under a lock; covered in #5.

## Embedded graph databases

- **Kuzu:** MIT, but the repository is **archived** (README: "Kuzu is working on something new", archived 2025-10; last push 2025-10-10). Old releases keep working. Do not build on it.
- **Ladybug:** LadybugDB/ladybug, 2k stars, MIT, embedded columnar graph DB with Cypher, pushed 2026-12-01. Cognee uses it by default. Young; I read no benchmarks or stability history.
- **FalkorDB:** 10.6k stars, source-available (GitHub reports NOASSERTION license, not an OSI license), server via Docker, with an embedded "lite" variant on Python 3.12+ used by Graphiti.
- **CozoDB:** MPL-2.0, embeddable Datalog relational-graph-vector DB; last push 2024-12-04, effectively dormant.
- Any of these adds a second storage engine, a query language, and a binary dependency per platform (Linux/WSL and macOS), for a dataset of probably thousands to low hundreds of thousands of rows.

## SQLite-based graph approaches

SQLite already provides what a small memory graph needs, all documented at sqlite.org: recursive common table expressions (lang_with.html) for multi-hop traversal; FTS5 with the `bm25()` ranking function (fts5.html). Optional vectors: sqlite-vec (asg017/sqlite-vec, Apache-2.0, 8.3k stars, last push 2026-05-18, so slower moving). Cognee and Basic Memory both use SQLite for their local state. I found no mature standalone "graph on SQLite" project worth adopting; the pattern is two tables, not a library.

Sketch (design suggestion, not from a source):
- `entities(id, kind, name, aliases)`; `edges(src, rel, dst, fact_id)`; `facts(id, text, entity_ids, source_ref, valid_from, valid_to, superseded_by)`; FTS5 over `facts.text` and entity names.
- Traversal by recursive CTE with a depth cap of 2-3.

## Benchmarks: what they say and how far to trust them

- **LongMemEval** (arXiv 2410.10813; 500 questions; five abilities: extraction, multi-session reasoning, temporal reasoning, knowledge updates, abstention; _S variant about 115k tokens, _M about 500 sessions). The paper's own design findings are about **flat** retrieval: decompose sessions into rounds for value granularity, **expand index keys with extracted facts**, and **time-aware query expansion**. Those lifted recall and answer accuracy in its framework; no graph needed. Commercial assistants and long-context LLMs dropped about 30% accuracy.
- **LoCoMo** (arXiv 2402.17753): very long multi-session conversations. Built on persona and temporal event graphs, but the evaluation is QA over dialogue.
- **DMR** (MemGPT team): Zep's paper itself notes it is weak; Zep moved to LongMemEval.
- **Trust problems:** every high number above is vendor-run, using different judge models and settings; Mem0 and Zep each contest the other's result on the same benchmark; Letta argues the benchmark does not discriminate between approaches. None of these benchmarks tests ea's real workload (one person's tasks, projects, decisions, preferences, over months, mostly typed by agents rather than chatted). Treat all as rough ordering evidence.
- Consistent across sources: structured memory beats **naive** RAG by about 5-15 points and cuts tokens/latency by an order of magnitude versus full-context. Graph variants add 0-2 points over a good flat hybrid store in the one head-to-head with numbers (Mem0 paper). Temporal handling is where graph-style stores show their clearest gain (Zep's knowledge-update gains; Mem0 reports its graph variant better on temporal questions).

## Comparison table

| Project | Store | LLM/embed on write | Needs service | License | Notes |
|---|---|---|---|---|---|
| Graphiti | Neo4j/FalkorDB/Neptune/Relate | LLM + embed | DB (embedded options new) | Apache-2.0 | Best fact-validity model; vendor benchmark wins |
| Mem0 v3 | vector + entity links | LLM + embed | vector store | Apache-2.0 | Dropped OSS graph mode |
| Cognee | SQLite + LanceDB + Ladybug | local GLiNER or LLM | none by default | Apache-2.0 | Many stores; no independent numbers |
| Letta | core blocks + archival/files | agent-driven | server | Apache-2.0 | Files + agent got 74% LoCoMo |
| Basic Memory | markdown + SQLite index | none (agent writes) | MCP process | AGPL-3.0 | Closest to old vault, with index |
| LightRAG | graph + vectors, in-memory default | LLM extract + embed | Postgres for prod | MIT | Document corpora |
| GraphRAG | graph + community summaries | heavy LLM | none | MIT | Expensive indexing, unsupported demo |
| Hindsight | Postgres (embedded pg0) | LLM | Docker or embedded | MIT | Unverified SOTA claim |
| Kuzu | embedded graph DB | n/a | none | MIT | Archived |

## Recommendation for ea v1

Keep one SQLite store per agent (WAL, FTS5) as truth, reached through the `ea` CLI. Within it:

1. **Facts as the unit**, each with provenance (source session/file), `valid_from`/`valid_to`, and supersede-not-overwrite. This is the one Graphiti idea with consistent evidence, and it is a few columns.
2. **Entity and edge tables, filled by the writing agent**, not by an extraction pipeline. The agent already knows what it is writing and is cheap at it. Pass entity names on `ea remember`; the CLI normalizes against existing names and aliases. No LLM call on write, no embedding service.
3. **Query verbs shaped for agents:** `ea find "<text>"` (FTS5 bm25 over facts and entities, returns a compact list with ids), `ea about <entity>` (facts, neighbors to depth 1), `ea timeline <entity>`, `ea show <id>`. Letta's result suggests an agent using plain search tools well matters more than the backend.
4. **Generated session-start index** lists top entities and recent facts, bounded in size, built mechanically.
5. **Store session transcripts or summaries as episodes** so every fact can be traced and re-derived.

**Defer:** embedded graph DB (Ladybug, FalkorDB-lite), Graphiti, Cognee, any LLM-driven entity extraction, community summaries, vector search (sqlite-vec) until FTS5 recall measurably fails on ea's own queries, and any benchmark-chasing.

**Trigger to revisit:** write a 30-50 question set from real principal queries now (cheap, from the old vault), run it against FTS5 + entity tables, and add embeddings first if recall is poor on paraphrase. Graph databases only if multi-hop queries over more than 2-3 hops are frequent and slow in SQLite, which I expect not.

## Open questions

- Does the principal want a visual graph view (an Obsidian-style map)? That is a rendering of the edges table, cheap to generate, and a different need from retrieval.
- Should entity normalization be strict (CLI rejects unknown entities) or loose (creates them)? Loose with an `ea entities --merge` cleanup is my suggestion, but unvalidated.
- Several sessions writing in parallel may create duplicate entities with different spellings; needs a test.
- No source gave RAM numbers for any option; if "light on the box" needs a hard number, measure Graphiti+Neo4j and Cognee locally.
- LoCoMo and LongMemEval results are vendor-run; an ea-specific eval is the only trustworthy test.

## Sources

- Graphiti README: https://github.com/getzep/graphiti ; Zep paper: https://arxiv.org/abs/2501.13956 ; Zep rebuttal of Mem0 numbers: https://blog.getzep.com/lies-damn-lies-statistics-is-mem0-really-sota-in-agent-memory/
- Mem0 README: https://github.com/mem0ai/mem0 ; v3 migration: https://docs.mem0.ai/migration/oss-v2-to-v3 ; paper: https://arxiv.org/abs/2504.19413
- Cognee README and docs: https://github.com/topoteretes/cognee , https://docs.cognee.ai/setup-configuration/overview
- Letta: https://github.com/letta-ai/letta ; filesystem benchmark: https://www.letta.com/blog/benchmarking-ai-agent-memory
- Basic Memory: https://github.com/basicmachines-co/basic-memory
- LightRAG: https://github.com/HKUDS/LightRAG , https://arxiv.org/abs/2410.05779 ; GraphRAG: https://github.com/microsoft/graphrag
- Hindsight: https://github.com/vectorize-io/hindsight
- Kuzu (archived): https://github.com/kuzudb/kuzu ; Ladybug: https://github.com/LadybugDB/ladybug ; FalkorDB: https://github.com/FalkorDB/FalkorDB ; CozoDB: https://github.com/cozodb/cozo
- LongMemEval: https://arxiv.org/abs/2410.10813 , https://github.com/xiaowu0162/LongMemEval ; LoCoMo: https://arxiv.org/abs/2402.17753
- SQLite recursive CTEs: https://sqlite.org/lang_with.html ; FTS5: https://sqlite.org/fts5.html ; sqlite-vec: https://github.com/asg017/sqlite-vec
- Earlier ea research: #4, #5 (research/second-brains-and-memory branch)
