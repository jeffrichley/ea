"""An agent's Store: typed, linked, dated rows in one SQLite file per agent.

The seams, in the order a verb meets them: `ea.memory.cli` registers the verbs;
`ea.memory.cli_common.open_store` resolves who is calling, which file, and read-only or
not; `ea.memory.store.MemoryStore` is the one module that touches the file (the CLI uses
it directly, the daemon through `ea.memory.stores.MemoryStores`); `ea.memory.schema.STEPS`
is the file's forward-only schema. Domain functions (`write.py`, `show.py`, and one module
per later concern) take a `MemoryStore` and raise `MemoryRefusal`, which only the CLI
turns into an exit code.
"""
