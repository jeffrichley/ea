"""The Store's schema: raw DDL in forward-only steps.

`PRAGMA user_version` is the number of steps applied. A ticket that changes the schema
appends one step to `STEPS`; a step already merged is never edited. Each step runs in
one transaction with its version bump.

Step 1 holds every core table, so later tickets add behaviour, not tables:

- `entities` and `records` carry a source (non-blank), a gist or title (length-checked)
  and a `stems` column that `ea.memory.text` fills, which the FTS5 tables index.
- A record names the entity it is about in `about_entity_id` (NOT NULL, foreign key):
  that is what makes "every record links at least one entity" a DB rule, since SQLite
  cannot check a link row inserted after the record. A trigger mirrors it into `links`.
- `links` is the one edge table (entity or record at either end); `aliases` has the
  `strict` flag; `kinds` holds the built-in kinds (agent-defined ones come later).
- `confirmations` is the history of write and confirm days that ranking reads.
- `change_log` is append-only (who, what, reason, when); `meta.forgetting = '1'` lifts
  the delete refusal for the principal's `forget`.
"""

from ea.memory.models import (
    BUILT_IN_ENTITY_KINDS,
    BUILT_IN_RECORD_KINDS,
    GIST_MAX,
    TITLE_MAX,
)


def _kinds(applies_to: str, names: tuple[str, ...]) -> str:
    rows = ", ".join(f"('{n}', '{applies_to}', '', 1)" for n in names)
    return f"INSERT INTO kinds(name, applies_to, description, builtin) VALUES {rows}"


def _fts(table: str, source: str, columns: str) -> tuple[str, ...]:
    """An external-content FTS5 table over `source`, kept in step by triggers."""
    new = ", ".join(f"new.{c}" for c in columns.split(", "))
    old = ", ".join(f"old.{c}" for c in columns.split(", "))
    return (
        f"CREATE VIRTUAL TABLE {table} USING fts5({columns}, "
        f"content='{source}', content_rowid='id')",
        f"CREATE TRIGGER {source}_fts_insert AFTER INSERT ON {source} BEGIN "
        f"INSERT INTO {table}(rowid, {columns}) VALUES (new.id, {new}); END",
        f"CREATE TRIGGER {source}_fts_delete AFTER DELETE ON {source} BEGIN "
        f"INSERT INTO {table}({table}, rowid, {columns}) "
        f"VALUES ('delete', old.id, {old}); END",
        f"CREATE TRIGGER {source}_fts_update AFTER UPDATE ON {source} BEGIN "
        f"INSERT INTO {table}({table}, rowid, {columns}) "
        f"VALUES ('delete', old.id, {old}); "
        f"INSERT INTO {table}(rowid, {columns}) VALUES (new.id, {new}); END",
    )


STEP_1: tuple[str, ...] = (
    "CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT NOT NULL)",
    "CREATE TABLE kinds("
    "name TEXT PRIMARY KEY, "
    "applies_to TEXT NOT NULL CHECK(applies_to IN ('entity', 'record')), "
    "description TEXT NOT NULL DEFAULT '', "
    "fields TEXT, "
    "builtin INTEGER NOT NULL DEFAULT 0)",
    _kinds("entity", BUILT_IN_ENTITY_KINDS),
    _kinds("record", BUILT_IN_RECORD_KINDS),
    "CREATE TABLE entities("
    "id INTEGER PRIMARY KEY, "
    "kind TEXT NOT NULL REFERENCES kinds(name), "
    "name TEXT NOT NULL CHECK(length(trim(name)) > 0), "
    f"gist TEXT NOT NULL CHECK(length(gist) <= {GIST_MAX}), "
    "source TEXT NOT NULL CHECK(length(trim(source)) > 0), "
    "path TEXT, "
    "fields TEXT, "
    "pin INTEGER NOT NULL DEFAULT 0, "
    "stems TEXT NOT NULL DEFAULT '', "
    "created_at TEXT NOT NULL, "
    "last_confirmed TEXT NOT NULL, "
    "CHECK(kind != 'document' OR length(trim(coalesce(path, ''))) > 0))",
    "CREATE UNIQUE INDEX entities_kind_name ON entities(kind, name COLLATE NOCASE)",
    "CREATE TRIGGER entities_kind_applies BEFORE INSERT ON entities "
    "WHEN (SELECT applies_to FROM kinds WHERE name = new.kind) IS NOT 'entity' "
    "BEGIN SELECT RAISE(ABORT, 'not an entity kind'); END",
    "CREATE TABLE records("
    "id INTEGER PRIMARY KEY, "
    "kind TEXT NOT NULL REFERENCES kinds(name), "
    f"title TEXT NOT NULL CHECK(length(trim(title)) > 0 AND length(title) <= {TITLE_MAX}), "
    "body TEXT NOT NULL DEFAULT '', "
    "fields TEXT, "
    "source TEXT NOT NULL CHECK(length(trim(source)) > 0), "
    "about_entity_id INTEGER NOT NULL REFERENCES entities(id), "
    "valid_from TEXT, "
    "valid_to TEXT, "
    "stems TEXT NOT NULL DEFAULT '', "
    "created_at TEXT NOT NULL, "
    "last_confirmed TEXT NOT NULL)",
    "CREATE TRIGGER records_kind_applies BEFORE INSERT ON records "
    "WHEN (SELECT applies_to FROM kinds WHERE name = new.kind) IS NOT 'record' "
    "BEGIN SELECT RAISE(ABORT, 'not a record kind'); END",
    "CREATE TABLE links("
    "id INTEGER PRIMARY KEY, "
    "from_kind TEXT NOT NULL CHECK(from_kind IN ('entity', 'record')), "
    "from_id INTEGER NOT NULL, "
    "to_kind TEXT NOT NULL CHECK(to_kind IN ('entity', 'record')), "
    "to_id INTEGER NOT NULL, "
    "type TEXT NOT NULL, "
    "created_at TEXT NOT NULL, "
    "UNIQUE(from_kind, from_id, to_kind, to_id, type))",
    "CREATE TRIGGER records_about_link AFTER INSERT ON records BEGIN "
    "INSERT INTO links(from_kind, from_id, to_kind, to_id, type, created_at) "
    "VALUES ('record', new.id, 'entity', new.about_entity_id, 'about', new.created_at); "
    "END",
    "CREATE TABLE aliases("
    "id INTEGER PRIMARY KEY, "
    "entity_id INTEGER NOT NULL REFERENCES entities(id) ON DELETE CASCADE, "
    "alias TEXT NOT NULL CHECK(length(trim(alias)) > 0), "
    "strict INTEGER NOT NULL DEFAULT 0, "
    "UNIQUE(entity_id, alias COLLATE NOCASE))",
    "CREATE TABLE confirmations("
    "id INTEGER PRIMARY KEY, "
    "subject_kind TEXT NOT NULL CHECK(subject_kind IN ('entity', 'record')), "
    "subject_id INTEGER NOT NULL, "
    "at TEXT NOT NULL, "
    "source TEXT NOT NULL, "
    "actor TEXT NOT NULL)",
    "CREATE TABLE change_log("
    "id INTEGER PRIMARY KEY, "
    "at TEXT NOT NULL, "
    "actor TEXT NOT NULL, "
    "action TEXT NOT NULL, "
    "subject_kind TEXT NOT NULL, "
    "subject_id TEXT NOT NULL, "
    "reason TEXT, "
    "detail TEXT)",
    "CREATE TRIGGER change_log_no_update BEFORE UPDATE ON change_log "
    "BEGIN SELECT RAISE(ABORT, 'the change log is append-only'); END",
    "CREATE TRIGGER change_log_no_delete BEFORE DELETE ON change_log "
    "WHEN (SELECT value FROM meta WHERE key = 'forgetting') IS NOT '1' "
    "BEGIN SELECT RAISE(ABORT, 'the change log is append-only'); END",
    *_fts("entities_fts", "entities", "name, gist, stems"),
    *_fts("records_fts", "records", "title, body, stems"),
)

# Step 2 (#124): the weekly hygiene flags a record untouched for 90 days or past its
# `valid_to`; the flag is when it was set, and a later run clears it once it no longer holds.
STEP_2: tuple[str, ...] = ("ALTER TABLE records ADD COLUMN stale_at TEXT",)

STEPS: list[tuple[str, ...]] = [STEP_1, STEP_2]
