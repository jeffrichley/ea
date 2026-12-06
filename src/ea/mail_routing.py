"""Which mail provider, and which secret, serve an account.

An account is Pepper's AgentMail inbox when a `mail-<account>` secret exists, else a
Google account when `ea connect google` made a token for it. A Google account's read
verbs use its read token and the verbs that make or change something use its act token,
so a missing act consent refuses with the step that mends it (`credentials.use`).
"""

from collections.abc import Callable
from dataclasses import dataclass

from ea.credentials import VERBS, Tag
from ea.google import token_secret
from ea.mail import MailProvider, account_secret


@dataclass
class MailRouting:
    """`pick(account, verb)`: the provider and secret name for one call."""

    default: MailProvider  # AgentMail (or a stand-in): the `mail-<account>` secrets
    gmail: MailProvider  # Google accounts
    names: Callable[[], list[str]]  # the vault's secret names

    def pick(self, account: str, verb: str) -> tuple[MailProvider, str]:
        """Where `verb` for `account` goes: the provider, and the secret it is run with."""
        held = self.names()
        own = account_secret(account)
        reading = VERBS[verb] is Tag.READ
        google = token_secret(account, "read" if reading else "act")
        if own not in held and any(
            token_secret(account, a) in held for a in ("read", "act")
        ):
            return self.gmail, google
        return self.default, own
