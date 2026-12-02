# How recall works: names, keywords and semantic search

Research for [#27](https://github.com/jeffrichley/ea/issues/27). Feeds the decision in #28 (does v1 need semantic search?). Context: #12 (auto-recall is a `UserPromptSubmit` hook that matches the message against entity names/aliases and keywords) and #25 (one SQLite store per agent, WAL + FTS5, no vectors in v1 until an eval says so).

**How to read this.** Claims about what a tool does cite the tool's own docs or source. Everything marked **[measured]** I ran myself (SQLite 3.53.1 FTS5 in Python; fastembed on an Apple Silicon Mac with 18 cores and 64 GB, **not the ea box**). Everything marked **[my judgment]** is a recommendation, not a sourced fact. The Pepper-style data is invented for teaching.

## 1. Recommendation (read this if nothing else)

1. **v1 ships names + aliases + FTS5 only. No embeddings.** The cheap, deterministic layers cover what auto-recall is for (the principal names a person, thing or project and the agent should already know the card). [my judgment]
2. **Make the FTS5 layer good first**: porter stemming for body text, a separate trigram index (or a small trigram-similarity function) over names/aliases only for typos, weighted columns, and plain SQL filters for dates. These close most of the "keyword miss" gap for almost no cost.
3. **Build the eval set from day one** (section 7): log every real auto-recall query plus what the agent ended up needing. Re-run it at ~50 labelled queries.
4. **Add embeddings only if the measured miss rate says so.** Proposed trigger: after the cheap fixes, FTS5 still misses the needed item in the top 5 on **more than ~10-15% of paraphrase-type queries** (not of all queries) *and* a prototype hybrid run recovers at least half of those misses. [my judgment; the number is a starting point, not a standard. Section 7.4]
5. **If embeddings are added**: local, small, CPU-only, vectors in the same SQLite file via sqlite-vec, fused with FTS5 by reciprocal rank fusion. It is an additive column and index, so deferring it costs nothing later if we store the text anyway.

My own small test below shows why not to assume embeddings are a free win: on six invented facts, a small local model ranked "the house leak" -> *roof repair* **outside its top 3**, and could not tell two Danas apart (section 5.1).

## 2. The three jobs, in one picture

Recall is three different problems. Different tools solve each.

| Job | Question it answers | Tool | Fails when |
|---|---|---|---|
| Name matching | "Which known *thing* did the message mention?" | Normalized alias table lookup | New nickname, typo, common-word name, two people share a name |
| Keyword search | "Which stored text shares *words* with the message?" | FTS5 + BM25 | Message and stored text use different words (leak vs roof) |
| Semantic search | "Which stored text means something *similar*?" | Embeddings + nearest neighbour | Needs exact identity (which Dana?), dates, numbers, rare names; adds cost |

Auto-recall in ea runs on every principal message, so it must be fast, cheap and *predictable*. That favours the first two.

## 3. Entity-name matching

### 3.1 How it works

An alias table maps every name an entity goes by to that entity. This is plain SQL, not "search":

```sql
create table entity (id integer primary key, kind text, name text);
create table alias  (entity_id integer references entity(id),
                     alias text,        -- as written: "Dr. Reyes"
                     alias_norm text);  -- lowercased, punctuation stripped: "dr reyes"
create index alias_norm_ix on alias(alias_norm);
```

At hook time (code, no model):

1. Normalize the message the same way (lowercase, strip punctuation, collapse whitespace).
2. Cut it into tokens, then generate every run of 1 to N tokens (N = longest alias in the table, ~4). These are the "n-grams" (word n-grams here, not character ones): for "did dana send it" you get `did`, `dana`, `send`, `it`, `did dana`, `dana send`, ...
3. Look each run up in `alias_norm` (an index lookup, microseconds). Prefer the longest match, so `dana reyes` wins over `dana`.
4. Each hit gives an entity id; fetch its card (the `about` summary) for injection.

Cost is tiny: a message of 20 words makes ~80 lookups on an indexed column.

### 3.2 Worked example: "did Dana send it?"

Store has one entity: **Dana Whitfield**, school administrator, aliases `dana`, `dana w`, `mrs whitfield`. Normalized message -> run `dana` hits -> inject her card plus recent facts: "Sent the permission slip form on Tuesday." One lookup, exact, no ranking guesswork. FTS5 would also find her here, but the alias table additionally resolves *"the school lady"* if that was recorded as an alias, which text search can't.

### 3.3 Disambiguation: two Danas

Add **Dana Reyes**, the accountant, alias `dana`. Now `dana` maps to two entities. A matcher must not silently pick one. Options, cheapest first: [my judgment]

- **Inject both, labelled.** One line each ("Dana Whitfield, school admin; Dana Reyes, accountant") plus the latest fact each. Costs ~300 chars, lets the agent (an LLM) resolve it from context ("did Dana send it?" after talking about a permission slip).
- **Score by recency and links.** Prefer the entity touched in the current session, linked to an entity already mentioned ("the school" -> Whitfield), or most recently confirmed. Show the loser as a one-liner.
- **Never merge by guessing.** ea's rule that the writing agent fills entity links on write (#25) is the right place to prevent ambiguity at the source (Mem0, by contrast, extracts entities from text automatically with spaCy, per its migration guide). Where two entities share a bare alias, the CLI can warn on `ea alias add` and ask for a qualified alias (`dana (accountant)`).

### 3.4 Where name matching fails

- **Common words as names** ("Will", "Mark", "May", "Joy"): a lookup on `will` fires on "I will call". Mitigations: require a capital letter in the original text for single-token person aliases, or mark such aliases "strict" and only match when capitalized mid-sentence. [my judgment]
- **Typos** ("Whitfeld"): exact lookup misses. See 3.5.
- **Unrecorded nicknames**: no alias row, no match. The writer agent must add aliases when it learns them (the write-side rule in #25).
- **Pronouns and descriptions** ("she", "the plumber"): not matched by names; description text lives in FTS5/embeddings, and the session's own context usually resolves pronouns.

### 3.5 Typos: fuzzy matching on the (small) alias table

FTS5's trigram tokenizer makes *substring* matching fast ([FTS5 docs §4.3.4](https://www.sqlite.org/fts5.html)): a query token can match any character sequence within a row, and substrings under 3 characters match nothing. That is substring matching, **not** typo tolerance: **[measured]** over an invented fact table, trigram `Whitfield` finds Dana Whitfield, but `Whitfeld` (one letter dropped) returns nothing, and `Dna` returns nothing.

For typos the alias table is small (hundreds to low thousands of rows), so do it in code: score each alias by trigram overlap (Jaccard of padded 3-grams) and accept above a threshold, only when there was no exact hit. **[measured]** on invented names:

| Typed | Best alias | Score | Next best |
|---|---|---|---|
| Whitfeld | Dana Whitfield | 0.33 | 0.00 |
| Danna Reyes | Dana Reyes | 0.77 | 0.17 (Whitfield) |
| Alvares | Mike Alvarez | 0.31 | 0.06 |
| Marlo | Marlow | 0.62 | 0.09 |
| dana | Dana Reyes 0.45, Dana Whitfield 0.33 | - | ambiguous, as expected |

Scores for a one-letter typo in a long word are lowish (0.31-0.33) but the gap to second place is large, so rank-gap rather than absolute value is the useful signal. The threshold should be tuned on the eval set. An edit-distance library (Levenshtein/rapidfuzz) is the standard alternative. Run fuzzy matching only on tokens that matched no alias exactly and aren't common English words, or "Marlo" will be corrected from every message containing "mar".

## 4. Keyword search: FTS5 and BM25

### 4.1 What FTS5 is

SQLite's built-in full-text index ([docs](https://www.sqlite.org/fts5.html)). You create a virtual table, insert rows, and query with `MATCH`. It builds an inverted index: for each *token* (a normalized word), the list of rows containing it. Searching is "look up the query's tokens, intersect or union the row lists, rank". Because it lives in the same SQLite file it adds no process, no RAM beyond SQLite's page cache, and a few tens of percent of the text size on disk (not measured here).

### 4.2 Tokenizers decide what "same word" means

Per the [FTS5 tokenizer docs](https://www.sqlite.org/fts5.html):

| Tokenizer | Behaviour | Use in ea |
|---|---|---|
| `unicode61` (default) | Splits on non-letter/number characters, folds case, removes diacritics by default (`remove_diacritics 1`). No stemming. | Names, codes |
| `ascii` | Only ASCII case-folds; non-ASCII are token characters | Rarely |
| `porter` | Wraps another tokenizer (default unicode61) and applies Porter stemming; designed for English | Body text and notes |
| `trigram` | Indexes 3-character sequences; supports substring queries and indexed `LIKE`/`GLOB`; options `case_sensitive`, `remove_diacritics` | Name/alias substring lookup |

**[measured] Stemming effect** on invented facts ("Plumber fixed the dripping faucet..."; "...replace the flashing on the north slope of the roof"):

| Query | unicode61 | porter |
|---|---|---|
| `faucet drips` | no hit | hit (drips -> drip, dripping -> drip) |
| `replacing roof` | no hit | hit (replacing -> replac, replace -> replac) |
| `house leak` | no hit | no hit |

Stemming fixes inflection (drips/dripping, replace/replacing). It does **not** fix different vocabulary (leak vs roof). That gap is exactly what embeddings claim to address.

Practical setup [my judgment]: one FTS5 table for facts/notes with `tokenize = 'porter unicode61'`, and name/alias lookups via the alias table (3.1), not FTS5. Add a trigram FTS5 table only if substring search over titles ("what was that Whit... thing") proves needed.

### 4.3 Ranking: BM25

`ORDER BY rank` (or `bm25(table, weights...)`) sorts matches. From the [docs](https://www.sqlite.org/fts5.html): `bm25()` returns a real where **better matches are numerically lower**; the formula includes a -1 so ascending `ORDER BY` returns the best first; constants are fixed at k1 = 1.2, b = 0.75; extra arguments are per-column weights, and `ORDER BY rank` is faster than `ORDER BY bm25(...)`.

Intuition: a term counts for more if it is rare across all rows (a rare name beats "the"), and extra repeats of a term help with diminishing returns; long documents are penalized slightly. Column weights let a hit in `title` outrank a hit in `body`:

```sql
select rowid, title from facts
where facts match 'dana'
order by bm25(facts, 10.0, 1.0);   -- title hits count 10x body hits
```

Other features that matter for hooks: prefix queries (`dan*`), `NEAR`, `snippet()`/`highlight()` for compact injected excerpts, and `fts5vocab` to inspect the index vocabulary (useful when diagnosing a miss).

**Query building is the catch.** A raw message ("did dana send it?") is not a valid FTS5 query (the `?` is a syntax error; default combination is AND). The hook must tokenize, drop stopwords, quote each token, and usually combine with `OR`, otherwise "did dana send it" requires every word to appear. **[measured]** `'leak OR roof OR house'` finds the roof fact, but only because the word "roof" was in the query.

### 4.4 Date handling

FTS5 does not understand dates; `last Tuesday` matches the text "Tuesday" and nothing else. Keep dates in columns (`valid_from`, `valid_to`, `occurred_at`) and filter in SQL. The hook (or the agent) resolves relative dates ("last Tuesday", "in March") to ranges *in code* before querying; then a date filter composes with name and keyword matches: `where valid_to is null or valid_to >= :today`. Embedding models are weak at exact numbers and dates (my judgment from how they work; verify with your own eval), so dates and amounts are a reason to keep the structured/keyword path even if semantic search is added.

## 5. Semantic search: embeddings

### 5.1 What an embedding is

A model turns text into a fixed-length vector (e.g. 384 numbers). Texts with similar meaning land near each other, so "find similar" is "find nearest vectors". It matches by meaning rather than shared words, which is the one thing FTS5 can't do.

**Worked example. Keyword miss, semantic hit?** Principal says "the house leak". Stored: *Roof repair: Contractor Mike Alvarez quoted $8,400 to replace the flashing on the north slope of the roof.* No shared word (verified: FTS5 returns nothing for `house leak`). Embeddings *could* connect leak -> roof, but:

**[measured]** bge-small-en-v1.5 via fastembed, six invented facts (roof repair, kitchen faucet, accountant Dana Reyes, water heater, attic moisture, school admin Dana Whitfield), cosine scores:

| Query | Top 3 (id: fact, score) | Verdict |
|---|---|---|
| "the house leak" | faucet 0.61, attic moisture 0.60, water heater 0.57 | **Roof repair not in top 3.** Plausible neighbours, wrong target. |
| "water damage upstairs" | attic moisture 0.69, water heater 0.60, roof 0.58 | Good: attic first, roof in top 3 |
| "who does my taxes" | accountant Dana Reyes 0.67 | Good |
| "did Dana send it?" | Dana Reyes (accountant) 0.62, Dana Whitfield 0.58 | **Cannot choose which Dana**; both close. Name matching must handle this. |

Lessons (n=4 queries over 6 facts: an illustration, not a benchmark): embeddings give *related* items, not the exact one; top-1 is unreliable; scores are crowded (the model's card says scores cluster roughly 0.6-1 and "what matters is the relative order of the scores, not the absolute value", [bge-small-en-v1.5 card](https://huggingface.co/BAAI/bge-small-en-v1.5)); and the embedding is *worst* at the identity question names solve best. In a real store with many more roof/water/house facts the leak query would have more chances to hit, which is why this must be measured on the real store, not on my toy.

### 5.2 Model options (local, CPU)

The box has no CUDA, so everything below is CPU.

| Model | Params | Dim | Context | License | Source |
|---|---|---|---|---|---|
| all-MiniLM-L6-v2 | 22.7M | 384 | 256 word pieces by default | Apache-2.0 | [card](https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2) |
| bge-small-en-v1.5 | 33.4M | 384 | 512 tokens | MIT | [card](https://huggingface.co/BAAI/bge-small-en-v1.5) (MTEB retrieval avg 51.68) |
| nomic-embed-text-v1.5 | ~0.1B | 768 (Matryoshka: 512/256/128/64) | 8192 | Apache-2.0 | [card](https://huggingface.co/nomic-ai/nomic-embed-text-v1.5) (MTEB 62.28 at 768, 61.96 at 512, 61.04 at 256) |

Details that bite: nomic requires task prefixes (`search_query:` / `search_document:`); bge recommends a query instruction for retrieval but says omitting it causes only slight degradation (v1.5); nomic models need `trust_remote_code=True` in older sentence-transformers. Short facts fit all contexts easily, so the long-context models buy nothing for ea.

**Runtime.** `fastembed` (Qdrant) runs ONNX Runtime instead of PyTorch, targets CPU, and defaults to bge-small-en-v1.5 ([README](https://github.com/qdrant/fastembed)). That avoids a multi-GB torch install on the box. The ea CLI is the only writer, so embeddings are computed at write time (once per fact) and at query time (once per message).

### 5.3 Measured cost (a Mac, not the box)

**[measured]** fastembed + bge-small-en-v1.5, Apple Silicon (18 cores): load + first embed 4.8 s (after the model was downloaded; download ~130 MB not measured); one short query ~1 ms (rounded, tiny input); 300 short facts embedded in 0.43 s; **peak process RSS ~500 MB** (includes Python, numpy, ONNX Runtime and the model). The box's CPU is weaker, and there is no CUDA, so expect slower; **re-measure on the box**. Two consequences: a hook that loads the model per message pays ~5 s every time, so a daemon/long-lived process must hold the model (RAM cost per process), or the hook calls a local embedding server run by the ea daemon.

**Disk.** A float32 vector is 4 x dim bytes: 384 dims = 1,536 bytes, so 10,000 facts = ~15 MB (arithmetic). int8 quantization is 4x smaller, binary 32x (Voyage docs describe both, [Anthropic embeddings guide](https://platform.claude.com/docs/en/build-with-claude/embeddings)); sqlite-vec supports float, int8 and binary vectors ([README](https://github.com/asg017/sqlite-vec)). Disk is not the constraint; RAM and complexity are.

### 5.4 Vectors in the same SQLite file: sqlite-vec

[sqlite-vec](https://github.com/asg017/sqlite-vec) is a pure-C, dependency-free SQLite extension (`pip install sqlite-vec`), successor to sqlite-vss, **pre-v1 ("expect breaking changes")**. Vectors live in a `vec0` virtual table; a KNN query ([vec0 docs](https://alexgarcia.xyz/sqlite-vec/features/vec0.html)):

```sql
create virtual table fact_vec using vec0(embedding float[384]);
select rowid, distance from fact_vec
where embedding match :query_vec and k = 5;
```

vec0 supports metadata columns (filter by `=`, `<`, etc. inside the KNN query, max 16) and partition keys. The pages I read do not state the search algorithm or give benchmarks; at ea's scale (thousands of facts per agent) even an exact scan is trivial, but verify. Same file means the same WAL, the same backup (`VACUUM INTO`, #12 item 15) and one transaction for fact + vector. Risks: pre-v1 API, extension loading must be allowed in the Python/SQLite build, and a model change means re-embedding everything (store model name per vector).

### 5.5 Hosted embedding APIs

- **Anthropic has no embedding model**; its docs point to Voyage AI ([guide](https://platform.claude.com/docs/en/build-with-claude/embeddings)). voyage-4-lite is described as "optimized for latency and cost"; 1024-dim default with 256/512/2048 options.
- **OpenAI** text-embedding-3-small: 1536 dims, 62,500 pages per dollar at ~800 tokens per page (so roughly $0.02 per million tokens, derived), 8192 token inputs; `dimensions` can shorten vectors ([embeddings guide](https://developers.openai.com/api/docs/guides/embeddings)).
- Cost in dollars is negligible at this scale. The real costs are **privacy** (the store holds personal and financial facts; Juniper reads untrusted email and Marlow holds finance, per #12; sending every fact and every message to a third party is a policy decision for the principal), a **network hop on every message** in the hook's latency budget, and an **outage/key dependency** in a path that today has none. Recommend local-only if embeddings are added. [my judgment]

## 6. Hybrid: combining keyword and semantic

Run both, get two ranked lists, merge them. Scores are not comparable (BM25 is unbounded, cosine is 0-1), so merge by **rank** instead: Reciprocal Rank Fusion. From [Cormack, Clarke, Buettcher, SIGIR 2009](http://cormack.uwaterloo.ca/cormacksigir09-rrf.pdf): `RRFscore(d) = sum over rankers of 1 / (k + rank(d))`, with k = 60 "fixed during a pilot investigation and not altered"; the paper reports RRF beating Condorcet Fuse and the individual rankers it combined.

Example, k = 60. Suppose the message is "roof leak quote": FTS5 ranks [roof-repair 1], the vector list is [faucet 1, attic 2, heater 3, roof-repair 4]. Roof-repair is in both lists: 1/61 + 1/64 = 0.0320, which beats faucet at 1/61 = 0.0164 (vector list only). A fact present in both lists beats one that is first in only one. In SQL it is one CTE per list and a `sum(1.0/(60+rank))` group by id: tens of lines, no model.

Other systems fuse differently and do not need to be copied: Mem0 v3 normalizes three signals (semantic, BM25, entity match) into one score; **only semantic results are candidates, BM25 and entity scores re-order them** ([Mem0 v2->v3 migration guide](https://docs.mem0.ai/migration/oss-v2-to-v3)). RRF keeps FTS5 and name hits as candidates in their own right, which suits ea better because name hits must never be dropped for lacking a semantic score. [my judgment]

## 7. How to decide: the eval

### 7.1 Build the query set from real use

- **Log** (in the daemon store or a file) every auto-recall invocation: message text, what was injected. Free, since the hook already runs.
- **Label** a sample: for each message, which store items *should* have been surfaced (ids). The principal's corrections ("you should have known X") and moments the agent ran `ea find` right after a bad injection are the highest-signal rows. A weekly 10-minute labelling pass by the principal or the owning agent is enough.
- **Tag each query by type**: direct name; alias/nickname; typo; paraphrase/description ("the house leak"); date-based; multi-hop. Overall recall hides that FTS5 should be ~perfect on names and might fail on paraphrases.
- **Target ~30-50 labelled queries** to start (the #25 recommendation), with at least 10 paraphrase-type. Add invented-but-realistic paraphrases of existing facts to cover cases real use hasn't produced yet (write the query *without looking at the stored wording*, or it is not a paraphrase test).

### 7.2 Metrics

- **recall@k**: fraction of queries where at least one needed item appears in the top k results. For auto-recall use k equal to what fits in ~1.5K chars (probably 3-5 cards). This is the number that matters: an item that isn't injected doesn't exist for the agent.
- **MRR** (mean of 1/rank of first needed item): optional, tracks ordering quality.
- **Injection precision** (how much of the injected text was relevant): matters because noise costs the 1.5K budget and distracts the agent.
- Also record latency of each method.

### 7.3 Procedure

1. Baseline: names+aliases only; then + FTS5 (porter); then + typo handling. Record recall@5 per query type each time.
2. Look at the misses by hand. Many are fixed by an alias, a writer-side rule or a query-builder tweak, not by embeddings.
3. Only then prototype hybrid (fastembed + sqlite-vec + RRF) on the same set and measure the *delta* on the remaining misses and the *new noise* it injects.

### 7.4 What miss rate justifies embeddings

No source gives a threshold; it is a cost/benefit call. [my judgment] Add embeddings when all hold:

- Paraphrase-type queries (not names) miss in top 5 more often than ~10-15% **after** stemming, aliases and typo handling, **and** those queries are a meaningful share of real traffic (e.g. over ~10-20% of messages).
- The prototype hybrid recovers at least half of those misses without lowering recall@5 on name queries (names and FTS5 hits must stay).
- Local latency and RAM on the box fit the hook's budget (section 5.3 numbers re-measured on the box).

If misses are mostly names/aliases/dates, embeddings won't help; fix those paths. Note also the escape hatch: the agent itself can issue several differently-worded `ea find` queries, which is a free query-expansion step by an LLM for paraphrase gaps on the *active* path, even when auto-recall (the passive path) stays keyword-only.

## 8. What other systems actually do

| System | Retrieval | Source |
|---|---|---|
| **claude-mem** | SQLite holds sessions/observations/summaries with FTS5 keyword search; **Chroma adds semantic search on top**; a hybrid search design. Docs say "SQLite holds the current memory content; Chroma holds its search projection" and that there is no transaction across the two. Injects a compact index at session start and exposes `search` -> `timeline` -> `get_observations` as progressive disclosure. The docs I read do not say how FTS5 and Chroma results are combined, nor what happens if Chroma is down. | [README](https://github.com/thedotmack/claude-mem), [search architecture](https://github.com/thedotmack/claude-mem/blob/main/docs/public/architecture/search-architecture.mdx) |
| **Mem0 (OSS v3)** | Preprocess (lemmatize, extract entities with spaCy), then semantic + BM25 + entity-match scoring, normalized and fused; defaults `top_k=20`, `threshold=0.1`; external graph store removed. | [migration guide](https://docs.mem0.ai/migration/oss-v2-to-v3) |
| **Letta** | Archival memory is "a semantically searchable database"; the agent calls `archival_memory_search` with a query and optional tags. Conversation search "searches through actual past messages"; the page names no method. Per #25, Letta's file-and-search agent scored 74.0 on LoCoMo (vendor-run). | [archival memory](https://docs.letta.com/guides/agents/archival-memory) |
| **Graphiti, Cognee, Basic Memory** | Covered in #25's findings; not re-researched here. | `research/graph-memory-stores.md` (#25) |

Pattern: every one of these has an embedding layer, and the ones that publish retrieval details pair it with keyword (BM25/FTS5) and entity/tag signals, so the hybrid design is the norm. None publishes an ablation I could find in these docs showing how much the embedding layer adds over keyword+entity for a personal store of ea's size. Their workloads (long chat histories, thousands of memories extracted automatically by an LLM) are also bigger and messier than ea's, where an agent writes deliberate, aliased, linked facts. That is the case for ea starting without vectors.

## 9. Open questions for #28

1. **Threshold.** Is ~10-15% paraphrase miss in top 5 the right trigger, or does the principal prefer a lower bar (embeddings cost little at this scale)?
2. **Where the model would live.** The daemon holding one embedding process for all stores (~500 MB RSS measured on the Mac with the whole Python stack) vs per-session load (~5 s). Needs measurement on the box.
3. **Privacy.** Local-only is the recommendation; confirm that hosted embedding of finance/household facts is off the table.
4. **sqlite-vec is pre-v1.** Acceptable to depend on, or keep vectors behind a thin adapter so a flat table plus numpy would also work at this scale?
5. **Who labels the eval.** Does the principal accept a weekly 10-minute labelling pass, or should the owning agent label from corrections it observes?
6. **Typo handling threshold and common-word guard** are untuned; they depend on the real alias table.
7. **Not measured here:** FTS5 index size and query latency at realistic row counts; embedding RAM/latency on the box; sqlite-vec scan time. All cheap to run once there is a real store.
