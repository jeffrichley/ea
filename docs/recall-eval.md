# Recall eval

Measures how often auto-recall brings up what it should, so the semantic-search
decision is made on data. Not part of `just check`.

    just recall-eval                       # synthetic store + docs/recall-eval/synthetic-labels.jsonl
    just recall-eval STORE LABELS          # any Store file and label file (e.g. outside the repo)
    uv run ea eval recall --store STORE --labels LABELS [--json]

It reports recall@5 per query type, the misses, and where the semantic-search trigger
stands. It opens the Store read-only and runs each query through `recall` as the
auto-recall does (limit 5, no session context).

## Label format

JSONL, one label per line; blank lines and lines starting `#` are skipped.

    {"query": "who fixes my pipes", "type": "paraphrase", "expected": ["e8"], "as_of": "2026-06-15"}

- `query`: the text asked (a user message or an `ea find` query).
- `type`: `name`, `typo` (a misspelt name), `paraphrase` (no shared words) or `date`.
- `expected`: ids (`e3` entity, `r12` record) that should come back. A label scores the
  share of them found in the top 5.
- `as_of` (optional): ISO date or time the query was asked, so relative dates ("last
  week") resolve as then. Default: now.

## Growing the set

`ea eval propose` (run by an agent, or `--store <agent>` at a terminal) reads the recall
log for turns where `ea find` found cards the injection missed, and prints review items
(`--json`: question, options, recommend). The agent files each as an unthreaded
`ea ask choice`. The options are "Add as name|typo|paraphrase|date" (each naming an
`ea eval confirm ...` command) and "Skip". The pick's follow-up runs `ea eval confirm`,
which appends the label to the install's file (`<EA_HOME>/eval/recall-labels.jsonl`, or
`--labels`). A principal correction is not used as a signal: nothing ties it to the
message whose recall should have carried the fact.

## Semantic-search trigger

Adopt semantic search when there are at least 50 labels, at least 10 of them paraphrase,
and paraphrase misses exceed 10-15% at top 5 (watch above 10%, triggered above 15%). The
report prints this rule and the current verdict.

## Synthetic set

`ea eval synth PATH` writes the made-up Store (`src/ea/memory/synthetic.py`) the repo's
labels are written against; its ids are stable. It is far below 50 labels by design.
