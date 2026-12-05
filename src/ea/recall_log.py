"""The recall log: each auto-recall, and the `ea find` that followed it in its turn.

It lives in the daemon store, not an agent's Store: it is the daemon's record of what it
injected. A turn is the stretch between two messages of one session, and every message
is logged (even one that injected nothing), so the latest entry of a session is always
the current turn's. An `ea find` that follows signals that the injection missed what
the agent needed; the eval set (#123) reads those. Entries older than the agent's
`log_days` are removed whenever it logs a new one.
"""

import re
from datetime import timedelta

import sqlalchemy as sa

from ea.store import Store, recall_followups_table, recall_log_table

_ENTITY_REF = re.compile(r"e(\d+)")
_RECENT = 50  # how many of a session's latest recalls say what it has touched


class RecallLog:
    """Reads and writes the recall log of the daemon store."""

    def __init__(self, store: Store) -> None:
        """Log into `store`, stamping with its clock."""
        self._store = store

    def record(  # noqa: PLR0913 -- one row's columns
        self,
        *,
        agent: str,
        session: str,
        message: str,
        injected: list[str],
        elapsed_ms: int,
        keep_days: int,
    ) -> None:
        """Log one recall, and drop `agent`'s entries older than `keep_days`."""
        now = self._store.now()
        cutoff = (now - timedelta(days=keep_days)).isoformat()
        with self._store.engine.begin() as conn:
            conn.execute(
                sa.delete(recall_log_table).where(
                    recall_log_table.c.agent == agent,
                    recall_log_table.c.at < cutoff,
                )
            )
            conn.execute(
                sa.insert(recall_log_table).values(
                    agent=agent,
                    session=session,
                    message=message,
                    injected=injected,
                    elapsed_ms=elapsed_ms,
                    at=now.isoformat(),
                )
            )

    def follow_up(self, session: str, query: str) -> bool:
        """Link an `ea find` of `session` to its latest recall; False if it has none."""
        with self._store.engine.begin() as conn:
            latest = conn.execute(
                sa.select(recall_log_table.c.id)
                .where(recall_log_table.c.session == session)
                .order_by(recall_log_table.c.id.desc())
                .limit(1)
            ).scalar()
            if latest is None:
                return False
            conn.execute(
                sa.insert(recall_followups_table).values(
                    recall_id=latest, query=query, at=self._store.now().isoformat()
                )
            )
        return True

    def touched(self, session: str) -> frozenset[int]:
        """The entity ids `session`'s recent recalls injected: what it has touched."""
        with self._store.engine.connect() as conn:
            rows = conn.execute(
                sa.select(recall_log_table.c.injected)
                .where(recall_log_table.c.session == session)
                .order_by(recall_log_table.c.id.desc())
                .limit(_RECENT)
            ).scalars()
            return frozenset(
                int(match.group(1))
                for refs in rows
                for ref in refs
                if (match := _ENTITY_REF.fullmatch(ref))
            )
