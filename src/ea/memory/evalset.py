"""The recall eval: labelled queries run against a Store, recall@5 per query type.

A label says "this query should bring up these ids". The set is a JSONL file (format in
`docs/recall-eval.md`); `evaluate` runs every label through `recall` the way the
auto-recall does and reports, per query type, how much of what was expected came back
in the top five. The report ends with the semantic-search trigger, so the decision to
add embeddings is made on these numbers and not on a feeling.
"""

import json
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from ea.memory.errors import Unusable
from ea.memory.recall import Context, recall
from ea.memory.store import MemoryStore

TOP = 5
TYPES = ("name", "typo", "paraphrase", "date")

# The trigger for semantic search (spec #53): enough labels to trust the number, and
# keyword recall missing paraphrases often enough to be worth the cost of embeddings.
MIN_LABELS = 50
MIN_PARAPHRASE_LABELS = 10
MISS_WATCH = 0.10  # above this, paraphrase misses are worth watching
MISS_ACT = 0.15  # above this, adopt semantic search


@dataclass(frozen=True)
class Label:
    """One labelled query: what to ask, what kind of query it is, what must come back.

    `as_of` is the moment the query is asked, for relative dates ("last week"); without
    it the eval uses the current time.
    """

    query: str
    type: str
    expected: tuple[str, ...]
    as_of: str | None = None

    def to_json(self) -> str:
        """The label as one JSONL line."""
        raw: dict[str, object] = {
            "query": self.query,
            "type": self.type,
            "expected": list(self.expected),
        }
        if self.as_of:
            raw["as_of"] = self.as_of
        return json.dumps(raw, ensure_ascii=False)


def parse_label(raw: object, where: str) -> Label:
    """A `Label` from one parsed JSON value; refuses anything malformed, naming `where`."""
    if not isinstance(raw, dict):
        raise Unusable(f"{where}: a label is a JSON object")
    query = raw.get("query")
    kind = raw.get("type")
    expected = raw.get("expected")
    as_of = raw.get("as_of")
    if not isinstance(query, str) or not query.strip():
        raise Unusable(f"{where}: `query` is the text asked, a non-empty string")
    if kind not in TYPES:
        raise Unusable(f"{where}: `type` is one of {', '.join(TYPES)}")
    if (
        not isinstance(expected, list)
        or not expected
        or not all(isinstance(ref, str) and ref[:1] in "er" for ref in expected)
    ):
        raise Unusable(f"{where}: `expected` is a non-empty list of ids (e3, r12)")
    if as_of is not None:
        if not isinstance(as_of, str):
            raise Unusable(f"{where}: `as_of` is an ISO date or time")
        try:
            datetime.fromisoformat(as_of)
        except ValueError:
            raise Unusable(f"{where}: `as_of` is an ISO date or time") from None
    return Label(query.strip(), kind, tuple(expected), as_of)


def load_labels(path: Path) -> list[Label]:
    """Every label in the JSONL file at `path`; blank lines and `#` lines are skipped."""
    if not path.exists():
        raise Unusable(f"no label file at {path}")
    labels = []
    for number, line in enumerate(path.read_text().splitlines(), start=1):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        where = f"{path.name}:{number}"
        try:
            raw = json.loads(line)
        except ValueError:
            raise Unusable(f"{where}: not valid JSON") from None
        labels.append(parse_label(raw, where))
    return labels


def append_label(path: Path, label: Label) -> bool:
    """Add `label` to the file at `path` (made if missing); False if already there."""
    if path.exists() and any(
        (old.query, old.type, old.expected) == (label.query, label.type, label.expected)
        for old in load_labels(path)
    ):
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    needs_newline = path.exists() and not path.read_text().endswith("\n")
    with path.open("a") as out:
        out.write(("\n" if needs_newline else "") + label.to_json() + "\n")
    return True


@dataclass(frozen=True)
class Result:
    """One label run: what came back in the top five against what was expected."""

    label: Label
    found: tuple[str, ...]

    @property
    def recall(self) -> float:
        """The share of the expected ids that came back (1.0 is a clean hit)."""
        return len(self.found) / len(self.label.expected)

    @property
    def missed(self) -> tuple[str, ...]:
        """The expected ids that did not come back."""
        return tuple(ref for ref in self.label.expected if ref not in self.found)


@dataclass(frozen=True)
class TypeScore:
    """Recall@5 for the labels of one query type."""

    type: str
    labels: int
    recall: float | None  # None when there are no labels of this type

    @property
    def miss_rate(self) -> float | None:
        """1 - recall@5."""
        return None if self.recall is None else 1 - self.recall


@dataclass
class Report:
    """The eval's outcome: per-type scores, every miss, and the trigger verdict."""

    results: list[Result] = field(default_factory=list)

    @property
    def scores(self) -> list[TypeScore]:
        """Recall@5 per query type, in the order of `TYPES`."""
        out = []
        for kind in TYPES:
            mine = [r for r in self.results if r.label.type == kind]
            out.append(
                TypeScore(
                    kind,
                    len(mine),
                    sum(r.recall for r in mine) / len(mine) if mine else None,
                )
            )
        return out

    @property
    def misses(self) -> list[Result]:
        """Every label that did not bring back everything expected."""
        return [r for r in self.results if r.missed]

    def trigger(self) -> str:
        """Where the semantic-search decision stands, and why."""
        total = len(self.results)
        paraphrase = next(s for s in self.scores if s.type == "paraphrase")
        if total < MIN_LABELS or paraphrase.labels < MIN_PARAPHRASE_LABELS:
            return (
                f"not enough labels to decide ({total} of {MIN_LABELS}, "
                f"{paraphrase.labels} paraphrase of {MIN_PARAPHRASE_LABELS})"
            )
        miss = paraphrase.miss_rate or 0.0
        if miss > MISS_ACT:
            return f"TRIGGERED: paraphrase misses {miss:.0%} at top {TOP} (> {MISS_ACT:.0%})"
        if miss > MISS_WATCH:
            return (
                f"watch: paraphrase misses {miss:.0%} at top {TOP} (> {MISS_WATCH:.0%})"
            )
        return f"not triggered: paraphrase misses {miss:.0%} at top {TOP}"


TRIGGER_RULE = (
    f"Semantic-search trigger: at least {MIN_LABELS} labels with at least "
    f"{MIN_PARAPHRASE_LABELS} paraphrase, and paraphrase misses above "
    f"{MISS_WATCH:.0%}-{MISS_ACT:.0%} at top {TOP}."
)


def evaluate(
    store: MemoryStore,
    labels: list[Label],
    set_clock: Callable[[datetime | None], None],
) -> Report:
    """Run `labels` against `store`, scoring each.

    `set_clock` points the Store's clock at a label's `as_of` (None: now) before it is
    asked.
    """
    report = Report()
    for label in labels:
        set_clock(_moment(label.as_of))
        hits = recall(store, label.query, context=Context(), limit=TOP)
        refs = {hit.ref for hit in hits}
        report.results.append(
            Result(label, tuple(ref for ref in label.expected if ref in refs))
        )
    return report


def _moment(as_of: str | None) -> datetime | None:
    if as_of is None:
        return None
    moment = datetime.fromisoformat(as_of)
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


def render(report: Report) -> str:
    """The report as text: recall@5 per type, the misses, then the trigger."""
    lines = [f"recall@{TOP} over {len(report.results)} labels"]
    for score in report.scores:
        value = "-" if score.recall is None else f"{score.recall:.0%}"
        lines.append(f"  {score.type:<11} {value:>5}  ({score.labels} labels)")
    if report.misses:
        lines.append("misses:")
        lines.extend(
            f"  [{miss.label.type}] {miss.label.query}: missed {', '.join(miss.missed)}"
            for miss in report.misses
        )
    lines.append(TRIGGER_RULE)
    lines.append(f"Trigger: {report.trigger()}")
    return "\n".join(lines)


def to_json(report: Report) -> str:
    """The report as JSON, for a script reading it."""
    return json.dumps(
        {
            "k": TOP,
            "labels": len(report.results),
            "types": {
                s.type: {"labels": s.labels, "recall": s.recall} for s in report.scores
            },
            "misses": [
                {
                    "query": m.label.query,
                    "type": m.label.type,
                    "missed": list(m.missed),
                }
                for m in report.misses
            ],
            "trigger": report.trigger(),
        }
    )
