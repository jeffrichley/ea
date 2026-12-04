"""Session tokens: how the daemon knows which agent is acting through `ea`.

The daemon issues one token per session (one launcher start) and puts it in the
session's environment; `ea` sends it on every call. The token names the agent, the
session and the one thread the session works in, and ends with the session.
Tokens live in memory only: a daemon restart ends every session anyway.
"""

import secrets
import uuid
from dataclasses import dataclass, replace


@dataclass(frozen=True)
class AgentSession:
    """Who a token speaks for."""

    token: str
    token_id: str  # names the token in logs and `ea whoami`; never the secret
    agent: str
    thread_id: str | None
    task_id: str | None = None
    read_only: bool = False  # a Check's token: it may read through `ea`, never change


class TokenRegistry:
    """Issues, looks up and revokes session tokens."""

    def __init__(self, base_url: str = "") -> None:
        """Start with no live sessions; `base_url` is where `ea` finds the daemon."""
        self._base_url = base_url
        self._live: dict[str, AgentSession] = {}
        self._reserved: dict[str, AgentSession] = {}

    def issue(
        self, agent: str, thread_id: str | None, task_id: str | None = None
    ) -> AgentSession:
        """Mint a token for a new session of `agent`.

        A chat session works in `thread_id`; a worker session works on `task_id`, in
        the task's thread if it has one.
        """
        session = AgentSession(
            token=secrets.token_urlsafe(32),
            token_id=uuid.uuid4().hex,
            agent=agent,
            thread_id=thread_id,
            task_id=task_id,
        )
        self._live[session.token] = session
        return session

    def issue_read_only(self, agent: str) -> AgentSession:
        """Mint a token for a Check: `agent`'s name, no thread, reads only."""
        session = AgentSession(
            token=secrets.token_urlsafe(32),
            token_id=uuid.uuid4().hex,
            agent=agent,
            thread_id=None,
            read_only=True,
        )
        self._live[session.token] = session
        return session

    def reserve(self, agent: str) -> AgentSession:
        """Mint a token for a spare process whose thread is not known yet.

        It speaks for no one (`lookup` finds nothing) until `bind` gives it a thread.
        """
        session = AgentSession(
            token=secrets.token_urlsafe(32),
            token_id=uuid.uuid4().hex,
            agent=agent,
            thread_id="",
        )
        self._reserved[session.token] = session
        return session

    def bind(self, token: str, thread_id: str) -> AgentSession:
        """Give a reserved token its thread, so the spare's session can act there."""
        session = replace(self._reserved.pop(token), thread_id=thread_id)
        self._live[token] = session
        return session

    def env(self, session: AgentSession) -> dict[str, str]:
        """The environment variables that let `ea` act as `session`."""
        return {"EA_TOKEN": session.token, "EA_URL": self._base_url}

    def lookup(self, token: str) -> AgentSession | None:
        """Return the live session the token belongs to, or None."""
        return self._live.get(token)

    def revoke(self, token: str) -> None:
        """End the token; it is refused from now on."""
        self._live.pop(token, None)
        self._reserved.pop(token, None)
