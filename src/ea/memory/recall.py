"""Recall matching: how a message or a query meets a Store.

`recall` is the one function both paths call: `ea find` (through `find.match`) and the
auto-recall hook, per message, with the session's context. It is pure reading and
holds no state; the caller owns the clock (the Store's), the budget (`limit`, and the
timeout, which the caller enforces) and the settings (`store.settings`).

Layers, best first:

1. Names and aliases. The message's words are matched against every entity name and
   non-strict alias, longest span first (`dana reyes` before `dana`), and against the
   single words inside multi-word names (`dana` finds `Dana Reyes`). Strict aliases
   never match alone: they exist so a bare word does not, which the full name covers.
2. Typos, on names only, for words with no exact hit anywhere (no name, no keyword).
   The closest names above the settings' `typo_threshold` win; ties are all returned.
3. Dates: phrases become day ranges. With entities matched, their records in range
   come next; keyword hits for records are held to the range.
4. Keywords: stopword-free stems through FTS5, any term, `bm25()` ranked.

Ambiguity: all entities matching the same words are returned together, ordered by
touched this session (`Context`), linked to another entity matched elsewhere in the
message, then most recently confirmed. A one-word match on a common word (a name or
alias such as "Will") is demoted behind everything else unless the session touched it
or a link supports it; as it sorts last, it appears only when a limit leaves room.
"""

from dataclasses import dataclass
from datetime import datetime
from difflib import SequenceMatcher, get_close_matches

from ea.memory.dates import find_dates
from ea.memory.errors import Unusable
from ea.memory.hit import HIT_MAX, Hit
from ea.memory.store import MemoryStore, current_record_sql
from ea.memory.text import fold, query_terms, stem, stopwords, words

MIN_TYPO_LENGTH = 4  # shorter words are too likely to be near some other word
TYPO_TIE = 0.03  # names this close to the best match are as likely: return them all
BM25_WEIGHTS = {"entities_fts": "10.0, 2.0, 1.0", "records_fts": "10.0, 1.0, 1.0"}
_WHEN = "substr(coalesce(r.valid_from, r.created_at), 1, 10)"
_CURRENT = current_record_sql("r")

# Sorting tiers, best first.
_NAME, _TYPO, _DATE, _KEYWORD = range(4)


@dataclass(frozen=True)
class Context:
    """What the caller knows about the conversation.

    `touched` is the ids of the entities this session has already written, shown or
    found: an ambiguous name resolves toward them.
    """

    touched: frozenset[int] = frozenset()


@dataclass
class _Candidate:
    """An entity a span of the message names."""

    entity: int
    span: int
    word: str  # the folded word or phrase that matched
    single: bool  # one word matched: the kind a common word can be
    exact: bool  # the whole name or alias, not a word inside one
    via: str
    ambiguous: bool = False
    supported: bool = False
    touched: bool = False
    linked: bool = False


@dataclass(frozen=True)
class _Entity:
    id: int
    kind: str
    name: str
    gist: str
    confirmed: str


class _Names:
    """Every entity's names and aliases, folded, ready to look words up in."""

    def __init__(self, store: MemoryStore) -> None:
        self.entities = {
            row[0]: _Entity(*row)
            for row in store.db.execute(
                "SELECT id, kind, name, gist, last_confirmed FROM entities"
            )
        }
        drop = stopwords(store.language)
        self.full: dict[tuple[str, ...], dict[int, str]] = {}
        self.parts: dict[str, set[int]] = {}
        strings = [(e.id, e.name, "name") for e in self.entities.values()]
        strings += store.db.execute(
            "SELECT entity_id, alias, 'alias' FROM aliases WHERE strict = 0"
        ).fetchall()
        for entity_id, text, via in strings:
            key = tuple(fold(w) for w in words(text))
            if not key:
                continue
            self.full.setdefault(key, {}).setdefault(entity_id, via)
            if len(key) > 1:
                for word in key:
                    if word not in drop:
                        self.parts.setdefault(word, set()).add(entity_id)
        self.longest = max((len(k) for k in self.full), default=0)
        self.known = {w for key in self.full for w in key if w not in drop}
        self.vocabulary = sorted(self.known)


def _is_common(word: str, store: MemoryStore) -> bool:
    """Whether `word` is common in the Store's language.

    A stopword, a word the settings list, or one more frequent than `common_zipf`.
    """
    recall = store.settings.recall
    if word in stopwords(store.language) or word in {
        fold(w) for w in recall.common_words
    }:
        return True
    if not store.language:
        return False
    from wordfreq import zipf_frequency  # noqa: PLC0415 -- slow to import, so lazy

    try:
        return zipf_frequency(word, store.language) >= recall.common_zipf
    except LookupError:  # a language wordfreq has no data for
        return False


def _spans(tokens: list[str], names: _Names) -> list[list[_Candidate]]:
    """Groups of candidates, one per span of `tokens` that names an entity."""
    used = [False] * len(tokens)
    groups: list[list[_Candidate]] = []
    for size in range(min(names.longest, len(tokens)), 0, -1):
        for start in range(len(tokens) - size + 1):
            if any(used[start : start + size]):
                continue
            key = tuple(tokens[start : start + size])
            found = {
                e: _Candidate(e, len(groups), " ".join(key), size == 1, True, via)
                for e, via in names.full.get(key, {}).items()
            }
            if size == 1:
                for e in names.parts.get(key[0], set()) - found.keys():
                    found[e] = _Candidate(e, len(groups), key[0], True, False, "part")
            if found:
                used[start : start + size] = [True] * size
                groups.append(list(found.values()))
    return groups


def _mark(
    groups: list[list[_Candidate]],
    store: MemoryStore,
    names: _Names,
    context: Context,
) -> list[_Candidate]:
    """Set ambiguity, touch and link support on every candidate; return them ordered."""
    ids = sorted({c.entity for group in groups for c in group})
    linked: set[tuple[int, int]] = set()
    if len(groups) > 1:
        marks = ", ".join("?" * len(ids))
        linked = {
            (a, b)
            for a, b in store.db.execute(
                "SELECT from_id, to_id FROM links WHERE from_kind = 'entity'"
                f" AND to_kind = 'entity' AND from_id IN ({marks})"
                f" AND to_id IN ({marks})",
                ids + ids,
            )
        }
    spans_of: dict[int, set[int]] = {}
    for group in groups:
        for c in group:
            spans_of.setdefault(c.entity, set()).add(c.span)
    for group in groups:
        for c in group:
            c.ambiguous = len(group) > 1
            c.touched = c.entity in context.touched
            c.linked = any(
                (c.entity, o) in linked or (o, c.entity) in linked
                for o in ids
                if o != c.entity and spans_of[o] - {c.span}
            )
            common = c.single and _is_common(c.word, store)
            c.supported = c.touched or c.linked or not common
    flat = [c for group in groups for c in group]
    # Stable sorts, least significant first: confirmed, linked, touched, then span.
    flat.sort(key=lambda c: names.entities[c.entity].confirmed, reverse=True)
    flat.sort(key=lambda c: c.linked, reverse=True)
    flat.sort(key=lambda c: c.touched, reverse=True)
    flat.sort(key=lambda c: c.span)
    return flat


def _has_exact_hit(store: MemoryStore, term: str) -> bool:
    quoted = f'"{term}"'
    return any(
        store.db.execute(
            f"SELECT 1 FROM {table} WHERE {table} MATCH ? LIMIT 1", (quoted,)
        ).fetchone()
        for table in ("entities_fts", "records_fts")
    )


def _typos(
    tokens: list[str], taken: set[int], store: MemoryStore, names: _Names
) -> list[_Candidate]:
    """Entities whose names a still-unmatched word is near, for names only."""
    drop = stopwords(store.language)
    found: list[_Candidate] = []
    for token in dict.fromkeys(tokens):
        if (
            len(token) < MIN_TYPO_LENGTH
            or token in drop
            or token in names.known
            or _is_common(token, store)
            or _has_exact_hit(store, stem(token, store.language))
        ):
            continue
        close = get_close_matches(
            token, names.vocabulary, n=5, cutoff=store.settings.recall.typo_threshold
        )
        if not close:
            continue
        ratios = {w: SequenceMatcher(None, token, w).ratio() for w in close}
        best = max(ratios.values())
        entities = {
            e
            for w, ratio in ratios.items()
            if ratio >= best - TYPO_TIE
            for e in _entities_with(w, names)
        } - taken
        group = [_Candidate(e, -1, token, True, False, "typo") for e in entities]
        for c in group:
            c.ambiguous = len(group) > 1
        found += sorted(
            group, key=lambda c: names.entities[c.entity].confirmed, reverse=True
        )
    return found


def _entities_with(word: str, names: _Names) -> set[int]:
    return {e for key, owners in names.full.items() if word in key for e in owners}


def _entity_hit(c: _Candidate, names: _Names) -> Hit:
    entity = names.entities[c.entity]
    return Hit(
        f"e{entity.id}", "entity", entity.kind, entity.name, entity.gist, 0.0,
        c.via, c.ambiguous,
    )  # fmt: skip


def _keyword_hits(  # noqa: PLR0913 -- the filters of one query
    store: MemoryStore,
    terms: list[str],
    *,
    skip: set[int],
    history: bool,
    ranges: list[tuple[str, str]],
    limit: int,
) -> list[Hit]:
    fts = " OR ".join(f'"{t}"' for t in terms)
    entities = store.db.execute(
        "SELECT e.id, e.kind, e.name, snippet(entities_fts, 1, '[', ']', '...', 12),"
        f" bm25(entities_fts, {BM25_WEIGHTS['entities_fts']})"
        " FROM entities_fts JOIN entities e ON e.id = entities_fts.rowid"
        " WHERE entities_fts MATCH ? ORDER BY 5 LIMIT ?",
        (fts, limit + len(skip)),
    ).fetchall()
    where, args = [], {"fts": fts, "now": store.now(), "limit": limit}
    if not history:
        where.append(_CURRENT)
    if ranges:
        clauses = []
        for number, (first, last) in enumerate(ranges):
            clauses.append(f"({_WHEN} >= :f{number} AND {_WHEN} < :l{number})")
            args[f"f{number}"], args[f"l{number}"] = first, last
        where.append(f"({' OR '.join(clauses)})")
    records = store.db.execute(
        "SELECT r.id, r.kind, r.title, snippet(records_fts, 1, '[', ']', '...', 12),"
        f" bm25(records_fts, {BM25_WEIGHTS['records_fts']})"
        " FROM records_fts JOIN records r ON r.id = records_fts.rowid"
        f" WHERE records_fts MATCH :fts {''.join(' AND ' + w for w in where)}"
        " ORDER BY 5 LIMIT :limit",
        args,
    ).fetchall()
    hits = [
        Hit(f"e{r[0]}", "entity", r[1], r[2], r[3], r[4])
        for r in entities
        if r[0] not in skip
    ]
    hits += [Hit(f"r{r[0]}", "record", r[1], r[2], r[3], r[4]) for r in records]
    return sorted(hits, key=lambda h: h.score)


def _date_hits(
    store: MemoryStore,
    about: list[int],
    ranges: list[tuple[str, str]],
    *,
    history: bool,
    limit: int,
) -> list[Hit]:
    """Records in `ranges`, those about `about` if any entity matched, newest first."""
    where, args = [], {"now": store.now(), "limit": limit}
    if not history:
        where.append(_CURRENT)
    clauses = []
    for number, (first, last) in enumerate(ranges):
        clauses.append(f"({_WHEN} >= :f{number} AND {_WHEN} < :l{number})")
        args[f"f{number}"], args[f"l{number}"] = first, last
    where.append(f"({' OR '.join(clauses)})")
    if about:
        marks = []
        for number, entity in enumerate(about):
            args[f"a{number}"] = entity
            marks.append(f":a{number}")
        where.append(
            "EXISTS (SELECT 1 FROM links l WHERE l.from_kind = 'record'"
            " AND l.from_id = r.id AND l.to_kind = 'entity'"
            f" AND l.to_id IN ({', '.join(marks)}))"
        )
    rows = store.db.execute(
        f"SELECT r.id, r.kind, r.title, {_WHEN} FROM records r"
        f" WHERE {' AND '.join(where)} ORDER BY 4 DESC, 1 DESC LIMIT :limit",
        args,
    ).fetchall()
    return [Hit(f"r{i}", "record", k, t, d, 0.0, "date") for i, k, t, d in rows]


def recall(
    store: MemoryStore,
    text: str,
    *,
    history: bool = False,
    context: Context = Context(),
    limit: int = HIT_MAX,
) -> list[Hit]:
    """Up to `limit` hits for `text`, best first (see the module docstring).

    Raises `Unusable` if `text` has no words. Reads `store.settings` and
    `store.language`; the clock is the Store's.
    """
    if not words(text):
        raise Unusable("missing query: `ea find <words>`")
    now = datetime.fromisoformat(store.now())
    ranges, rest = find_dates(text, now, store.language)
    spans = [(r.start.isoformat(), r.end.isoformat()) for r in ranges]
    tokens = [fold(w) for w in words(rest)]
    names = _Names(store)

    candidates = _mark(_spans(tokens, names), store, names, context)
    taken = {c.entity for c in candidates}
    typos = _typos(tokens, taken, store, names)
    taken |= {c.entity for c in typos}

    ranked: list[tuple[tuple[int, int], Hit]] = []
    ranked += [
        ((0 if c.supported else 1, _NAME), _entity_hit(c, names)) for c in candidates
    ]
    ranked += [((0, _TYPO), _entity_hit(c, names)) for c in typos]
    terms = query_terms(rest, store.language)
    if spans:
        # With no entity to anchor them, dates only back up the keywords.
        tier = _DATE if taken or not terms else _KEYWORD + 1
        ranked += [
            ((0, tier), h)
            for h in _date_hits(
                store, sorted(taken), spans, history=history, limit=limit
            )
        ]
    if terms:
        keyword = _keyword_hits(
            store, terms, skip=taken, history=history, ranges=spans, limit=limit
        )
        ranked += [((0, _KEYWORD), h) for h in keyword]
    ranked.sort(key=lambda pair: pair[0])  # stable: layer order holds within a rank
    unique: dict[str, Hit] = {}
    for _rank, hit in ranked:
        unique.setdefault(hit.ref, hit)
    return list(unique.values())[:limit]


def warm(language: str) -> None:
    """Import what a first recall would, so it costs milliseconds, not a second.

    `dateparser` and `wordfreq` load lazily (about 0.7 s together); a long-lived
    process that recalls on a budget, the daemon, calls this once at start.
    """
    find_dates("today", datetime.fromisoformat("2026-01-01T00:00:00"), language)
    if language:
        from wordfreq import zipf_frequency  # noqa: PLC0415 -- the slow import to warm

        zipf_frequency("will", language)
