"""Recall for a session: match a message to its agent's Store, and log it.

One place both callers use: the API route the hook asks (`ea.recall_api`) and the
worker manager, which gives a task's brief the same recall (`ea.workers`).
"""

from ea.memory.autorecall import Injection, auto_recall
from ea.memory.errors import MemoryRefusal
from ea.memory.recall import Context
from ea.memory.stores import MemoryStores
from ea.recall_log import RecallLog
from ea.tokens import AgentSession


class Recaller:
    """Recall for sessions, over the agents' Stores and the recall log."""

    def __init__(self, stores: MemoryStores, log: RecallLog) -> None:
        """Read Stores from `stores`; log every recall in `log`."""
        self._stores = stores
        self.log = log

    def has_store(self, agent: str) -> bool:
        """Whether `agent` has a Store file."""
        return agent in self._stores.agents()

    def recall(self, session: AgentSession, message: str) -> Injection:
        """The cards for `message` in `session`, logged; empty if its agent has no Store.

        The agent's settings set the budgets; what the session's earlier recalls
        injected breaks ties between entities that match the same words.
        """
        try:
            store = self._stores.open(session.agent)
        except MemoryRefusal:  # no Store yet, or not at this version: nothing to recall
            return Injection()
        try:
            injection = auto_recall(
                store,
                message,
                context=Context(touched=self.log.touched(session.token_id)),
            )
            keep_days = store.settings.recall.log_days
        finally:
            store.close()
        if injection.ran:
            self.log.record(
                agent=session.agent,
                session=session.token_id,
                message=message,
                injected=list(injection.refs),
                elapsed_ms=injection.elapsed_ms,
                keep_days=keep_days,
            )
        return injection
