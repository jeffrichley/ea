"""Credentialed use: grants, the usage log, and the one way a secret reaches a call.

The daemon runs every credentialed verb. A route calls `Credentials.use(agent, secret,
verb, call)`: it checks the grant, takes the value from the vault, passes it only to
`call`, and logs the use (agent, secret, verb, its tag, time, outcome; never a value).
An agent never sees a value; a refusal carries no value either.

`VERBS` is the one place every integration verb is tagged read, own, change or
outbound (ADR 0008); a new verb is added there before it can use a secret.
"""

from collections.abc import Callable
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Literal

import sqlalchemy as sa

from ea.store import (
    Store,
    secret_grants_table,
    secret_meta_table,
    secret_uses_table,
)
from ea.vault import Vault

STALE_AFTER = timedelta(days=90)

Outcome = Literal["ok", "failed", "ungranted", "missing", "reconnect"]


class Tag(StrEnum):
    """What a verb does to the world, so gating can be switched on per tier later."""

    READ = "read"
    OWN = "own"
    CHANGE = "change"
    OUTBOUND = "outbound"


VERBS: dict[str, Tag] = {
    "mail search": Tag.READ,
    "mail read": Tag.READ,
    "mail draft": Tag.OWN,
    "mail label": Tag.CHANGE,
    "mail send": Tag.OUTBOUND,
    "mail reply": Tag.OUTBOUND,
    "calendar list": Tag.READ,
    "calendar show": Tag.READ,
    "calendar create": Tag.OUTBOUND,  # an invitation reaches the attendees
    "calendar respond": Tag.OUTBOUND,  # the organizer is told
    "calendar update": Tag.CHANGE,
    "drive find": Tag.READ,
    "drive read": Tag.READ,
    "drive upload": Tag.OWN,
}


class SecretRefusedError(Exception):
    """A secret was not used; `outcome` says why and the message names the next step."""

    def __init__(self, outcome: Outcome, message: str) -> None:
        """Refuse with `outcome` (ungranted, missing or reconnect) and a one-line `message`."""
        super().__init__(message)
        self.outcome = outcome


class Credentials:
    """The vault, who may use what, and the log of every use."""

    def __init__(self, vault: Vault, store: Store) -> None:
        """Keep values in `vault`; grants and the usage log in `store`."""
        self._vault = vault
        self._store = store
        # A secret whose connection is broken: the message to refuse its use with
        # (Google sets this: a revoked token needs the principal to reconnect).
        self.holds: Callable[[str], str | None] = lambda _secret: None

    def set_secret(self, name: str, value: str, agents: list[str]) -> str | None:
        """Store `name`, and grant it to `agents` (grants already made stay).

        Returns the vault's recovery key when this made the vault, to show once.
        """
        recovery_key = self._vault.set(name, value)
        with self._store.engine.begin() as conn:
            conn.execute(
                sa.insert(secret_meta_table)
                .prefix_with("OR IGNORE")
                .values(secret=name, set_at=self._store.now().isoformat())
            )
            for agent in agents:
                conn.execute(
                    sa.insert(secret_grants_table)
                    .prefix_with("OR IGNORE")
                    .values(secret=name, agent=agent)
                )
        return recovery_key

    def recover(self, recovery_key: str) -> None:
        """Open a copied vault with its recovery key; VaultError if it is wrong."""
        self._vault.recover(recovery_key)

    def names(self) -> list[str]:
        """The names of every stored secret."""
        return self._vault.names()

    def grants(self) -> dict[str, list[str]]:
        """Each secret's granted agents; a secret nobody may use maps to `[]`."""
        with self._store.engine.connect() as conn:
            rows = conn.execute(
                sa.select(secret_grants_table).order_by(
                    secret_grants_table.c.secret, secret_grants_table.c.agent
                )
            )
            granted: dict[str, list[str]] = {}
            for row in rows:
                granted.setdefault(row.secret, []).append(row.agent)
        return {name: granted.get(name, []) for name in self._vault.names()}

    def grant(self, secret: str, agent: str) -> None:
        """Grant `secret` to `agent` (a grant already made stays)."""
        with self._store.engine.begin() as conn:
            conn.execute(
                sa.insert(secret_grants_table)
                .prefix_with("OR IGNORE")
                .values(secret=secret, agent=agent)
            )

    def revoke(self, secret: str, agent: str) -> None:
        """Take `agent`'s grant of `secret` away; the next use is refused."""
        with self._store.engine.begin() as conn:
            conn.execute(
                sa.delete(secret_grants_table).where(
                    secret_grants_table.c.secret == secret,
                    secret_grants_table.c.agent == agent,
                )
            )

    def idle(self) -> dict[str, tuple[str | None, bool]]:
        """Each secret's last successful use (or None) and whether it is stale.

        A secret is stale once 90 days have passed since its last successful use, or since
        it was stored if never used. A refused use is not a use. A secret stored before
        the log began counts from the first time it is listed.
        """
        now = self._store.now()
        names = self._vault.names()
        with self._store.engine.begin() as conn:
            for name in names:
                conn.execute(
                    sa.insert(secret_meta_table)
                    .prefix_with("OR IGNORE")
                    .values(secret=name, set_at=now.isoformat())
                )
            set_at = {
                r.secret: r.set_at for r in conn.execute(sa.select(secret_meta_table))
            }
            last = {
                r.secret: r.last
                for r in conn.execute(
                    sa.select(
                        secret_uses_table.c.secret,
                        sa.func.max(secret_uses_table.c.at).label("last"),
                    )
                    .where(secret_uses_table.c.outcome == "ok")
                    .group_by(secret_uses_table.c.secret)
                )
            }
        return {
            name: (
                last.get(name),
                now - datetime.fromisoformat(last.get(name) or set_at[name])
                >= STALE_AFTER,
            )
            for name in names
        }

    def use[T](self, agent: str, secret: str, verb: str, call: Callable[[str], T]) -> T:
        """Run `call(value)` for `agent` if `secret` is granted to it; log the use.

        Raises `SecretRefusedError` for a missing or ungranted secret. An error from `call`
        is logged as failed and raised as it is.
        """
        tag = VERBS[verb]
        if secret not in self._vault.names():
            self._log(agent, secret, verb, tag, "missing")
            raise SecretRefusedError(
                "missing",
                f"no secret {secret}: ask the principal to run "
                f"`ea secret set {secret} --for {agent}`",
            )
        if agent not in self.grants()[secret]:
            self._log(agent, secret, verb, tag, "ungranted")
            raise SecretRefusedError(
                "ungranted",
                f"{secret} is not granted to {agent}: ask the principal to run "
                f"`ea secret set {secret} --for {agent}`",
            )
        held = self.holds(secret)
        if held is not None:
            self._log(agent, secret, verb, tag, "reconnect")
            raise SecretRefusedError("reconnect", held)
        value = self._vault.value(secret)
        assert value is not None  # named above, and the vault only grows
        try:
            result = call(value)
        except Exception:
            self._log(agent, secret, verb, tag, "failed")
            raise
        self._log(agent, secret, verb, tag, "ok")
        return result

    def with_value[T](self, secret: str, call: Callable[[str], T]) -> T:
        """Run `call(value)` for the daemon's own upkeep (refreshing a token): no grant, no log.

        Never for an agent's verb: that is `use`. The value goes only to `call`.
        """
        value = self._vault.value(secret)
        if value is None:
            raise SecretRefusedError("missing", f"no secret {secret}")
        return call(value)

    def uses(
        self, agent: str | None = None, secret: str | None = None
    ) -> list[dict[str, str]]:
        """The usage log, oldest first; only `agent`'s and `secret`'s rows when given."""
        with self._store.engine.connect() as conn:
            query = sa.select(secret_uses_table).order_by(secret_uses_table.c.id)
            if agent is not None:
                query = query.where(secret_uses_table.c.agent == agent)
            if secret is not None:
                query = query.where(secret_uses_table.c.secret == secret)
            rows = conn.execute(query)
            return [
                {
                    "agent": r.agent,
                    "secret": r.secret,
                    "verb": r.verb,
                    "tag": r.tag,
                    "at": r.at,
                    "outcome": r.outcome,
                }
                for r in rows
            ]

    def _log(
        self, agent: str, secret: str, verb: str, tag: Tag, outcome: Outcome
    ) -> None:
        with self._store.engine.begin() as conn:
            conn.execute(
                sa.insert(secret_uses_table).values(
                    agent=agent,
                    secret=secret,
                    verb=verb,
                    tag=tag.value,
                    at=self._store.now().isoformat(),
                    outcome=outcome,
                )
            )
