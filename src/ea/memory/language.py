"""Keeping a Store's `stems` in the language its agent's settings name.

`stems` hold stemmed words, so they are only right for the language they were written
in. The file remembers that language in `meta`; when the setting differs (a switch, or a
file written before there was one), the next write-open re-stems every row in one
transaction. The FTS5 tables follow through their update triggers. Read-only opens never
re-stem: they query in the language the file already holds.
"""

from ea.memory.store import MemoryStore
from ea.memory.text import index_text


def adopt_language(store: MemoryStore, language: str) -> None:
    """Make `language` the Store's, re-stemming its rows if the file holds another."""
    store.language = language
    if store.stored_language() == language:
        return
    with store.txn():
        for table, columns in (("entities", "name, gist"), ("records", "title, body")):
            first, second = columns.split(", ")
            rows = store.db.execute(f"SELECT id, {first}, {second} FROM {table}")
            fresh = [
                (index_text(f"{a} {b}", language), row_id) for row_id, a, b in rows
            ]
            store.db.executemany(f"UPDATE {table} SET stems = ? WHERE id = ?", fresh)
        store.db.execute(
            "INSERT INTO meta(key, value) VALUES ('language', ?)"
            " ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (language,),
        )
