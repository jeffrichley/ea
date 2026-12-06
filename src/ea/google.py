"""Google OAuth: connect an account, keep its tokens fresh, check the connection.

The principal makes their own Personal-audience OAuth client (`google-client` in the
vault). Each account is then connected through up to two consents, so that read and
act access are separate secrets (a reader agent cannot send):

- `google-<account>-read`: read-only scopes for mail, calendar and drive;
- `google-<account>-act`: the scopes to draft, send, label, create and upload.

A token secret's value is JSON (`refresh_token`, `access_token`, `expires_at`, `scope`);
only `access_token_of` opens it, for a provider's one call. The daemon refreshes access
tokens itself (`refresh_due`, run on a timer) and records each secret's standing in the
daemon's settings (`ok`, `reconnect` when Google refused the refresh, `unreachable`
for an outage). `status` and `check` show those standings and never a value.
"""

import base64
import hashlib
import json
import re
import secrets
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from http import HTTPStatus
from typing import Any, Literal
from urllib.parse import urlencode

import httpx

from ea.credentials import Credentials
from ea.mail import ProviderError
from ea.store import Store
from ea.vault import VaultError

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
USERINFO_URL = "https://openidconnect.googleapis.com/v1/userinfo"

Access = Literal["read", "act"]
ACCESSES: tuple[Access, ...] = ("read", "act")

_API = "https://www.googleapis.com/auth/"
SCOPES: dict[Access, tuple[str, ...]] = {
    "read": (
        "openid",
        "email",
        f"{_API}gmail.readonly",
        f"{_API}calendar.readonly",
        f"{_API}drive.readonly",
    ),
    "act": (
        f"{_API}gmail.modify",
        f"{_API}gmail.send",
        f"{_API}calendar.events",
        f"{_API}drive.file",
    ),
}

CLIENT_SECRET = "google-client"
ACCOUNT = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
_TOKEN_NAME = re.compile(
    r"google-(?P<account>[a-z0-9]+(?:-[a-z0-9]+)*)-(?P<access>read|act)"
)
REFRESH_WITHIN = timedelta(minutes=10)  # an access token lasts an hour
PENDING_FOR = timedelta(minutes=15)  # how long a consent may take
FEATURES = ("mail", "calendar", "drive")  # the features Google connects


# The walk-through for making the OAuth client, one step each (the CLI and the PWA show it).
CLIENT_STEPS = [
    (
        "Make a Google Cloud project",
        [
            "Open https://console.cloud.google.com/projectcreate",
            "Sign in with the Google account you will use for ea.",
            "Project name: ea. Leave Organization as it is. Click Create.",
            "Wait for the bell icon (top right) to say the project is created, then "
            "pick it in the project picker at the top left.",
        ],
    ),
    (
        "Turn on the three Google services",
        [
            "Open each address and click the blue Enable button:",
            "  Gmail:    https://console.cloud.google.com/apis/library/gmail.googleapis.com",
            "  Calendar: https://console.cloud.google.com/apis/library/calendar-json.googleapis.com",
            "  Drive:    https://console.cloud.google.com/apis/library/drive.googleapis.com",
        ],
    ),
    (
        "Set up the consent screen as Personal",
        [
            "Open https://console.cloud.google.com/auth/overview and click Get started.",
            "App name: ea. User support email: your own address. Click Next.",
            "Audience: choose Personal (only your own account; no review by Google,",
            "  and the login does not expire after 7 days). Click Next.",
            "Contact email: your own address. Tick the agreement box, then Continue, "
            "then Create.",
        ],
    ),
    (
        "Make the OAuth client",
        [
            "Open https://console.cloud.google.com/auth/clients and click Create client.",
            "Application type: Desktop app. Name: ea. Click Create.",
            "A box shows a Client ID and a Client secret. Keep that box open: you will "
            "paste both next.",
        ],
    ),
]

State = Literal["ok", "reconnect", "unreachable"]


class GoogleError(Exception):
    """A connect step failed; the message names what to do next."""


def token_secret(account: str, access: Access) -> str:
    """The vault name of an account's read or act token."""
    return f"google-{account}-{access}"


def parse_token_name(name: str) -> tuple[str, Access] | None:
    """The account and access a token secret's vault name stands for, else None."""
    match = _TOKEN_NAME.fullmatch(name)
    if match is None:
        return None
    return match["account"], "read" if match["access"] == "read" else "act"


def access_token_of(credential: str) -> str:
    """The bearer token inside a token secret's value, for one provider call."""
    token: str = json.loads(credential)["access_token"]
    return token


@dataclass(frozen=True)
class TokenStanding:
    """One token secret's last known standing, never its value."""

    secret: str
    access: Access
    state: State
    at: str
    detail: str | None = None


@dataclass(frozen=True)
class AccountStatus:
    """An account's connection: its email (if known) and its read and act tokens."""

    account: str
    email: str | None
    read: TokenStanding | None
    act: TokenStanding | None


@dataclass(frozen=True)
class Begun:
    """A consent to send the principal to: open `url`; `state` comes back with the code."""

    url: str
    state: str


@dataclass
class _Pending:
    account: str
    access: Access
    redirect_uri: str
    verifier: str
    agents: list[str]
    expires: datetime


def _challenge(verifier: str) -> str:
    digest = hashlib.sha256(verifier.encode()).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode()


class Google:
    """Connect Google accounts and keep their tokens alive, over `httpx`."""

    def __init__(
        self,
        credentials: Credentials,
        store: Store,
        http: httpx.Client,
        clock: Callable[[], datetime],
    ) -> None:
        """Keep tokens in `credentials`, standings in `store`; talk to Google by `http`."""
        self._credentials = credentials
        self._store = store
        self._http = http
        self._clock = clock
        self._pending: dict[str, _Pending] = {}
        self.on_connected: Callable[[], None] = lambda: None
        # Called with (account, needs_reconnect) when an account starts or stops
        # needing a reconnect: the daemon raises or clears the Needs-you card.
        self.on_reconnect: Callable[[str, bool], None] = lambda _a, _n: None
        credentials.holds = self.reconnect_hold

    # -- the client ---------------------------------------------------------

    def set_client(self, client_id: str, client_secret: str) -> str | None:
        """Keep the principal's OAuth client; no agent is granted it.

        Returns the vault's recovery key when this made the vault, to show once.
        """
        return self._credentials.set_secret(
            CLIENT_SECRET,
            json.dumps({"client_id": client_id, "client_secret": client_secret}),
            [],
        )

    def has_client(self) -> bool:
        """Whether an OAuth client is stored."""
        return CLIENT_SECRET in self._credentials.names()

    def _client(self) -> dict[str, str]:
        if not self.has_client():
            raise GoogleError("no OAuth client yet: run `ea connect google`")
        client: dict[str, str] = self._credentials.with_value(CLIENT_SECRET, json.loads)
        return client

    # -- consent ------------------------------------------------------------

    def begin(
        self, account: str, access: Access, redirect_uri: str, agents: list[str]
    ) -> Begun:
        """Start one consent: the address to open and the state that comes back."""
        if not ACCOUNT.fullmatch(account):
            raise GoogleError(
                f"{account!r} is not an account name: use lower-case letters, digits and -"
            )
        client = self._client()
        verifier = secrets.token_urlsafe(48)
        state = secrets.token_urlsafe(24)
        now = self._clock()
        self._pending = {k: p for k, p in self._pending.items() if p.expires > now}
        self._pending[state] = _Pending(
            account, access, redirect_uri, verifier, agents, now + PENDING_FOR
        )
        query = urlencode(
            {
                "client_id": client["client_id"],
                "redirect_uri": redirect_uri,
                "response_type": "code",
                "scope": " ".join(SCOPES[access]),
                "access_type": "offline",
                "prompt": "consent",
                "include_granted_scopes": "false",
                "code_challenge": _challenge(verifier),
                "code_challenge_method": "S256",
                "state": state,
            }
        )
        return Begun(f"{AUTH_URL}?{query}", state)

    def finish(self, state: str, code: str) -> AccountStatus:
        """Trade the consent's code for tokens and store them as the account's secret."""
        pending = self._pending.pop(state, None)
        if pending is None or pending.expires <= self._clock():
            raise GoogleError(
                "that consent is unknown or too old: run `ea connect google` again"
            )
        client = self._client()
        body = self._token_call(
            {
                "grant_type": "authorization_code",
                "code": code,
                "code_verifier": pending.verifier,
                "redirect_uri": pending.redirect_uri,
                "client_id": client["client_id"],
                "client_secret": client["client_secret"],
            }
        )
        granted = set(str(body.get("scope", "")).split())
        missing = [s for s in SCOPES[pending.access] if s not in granted]
        if missing:
            raise GoogleError(
                "some permissions were left unticked on Google's screen: "
                "run `ea connect google` again and tick every box"
            )
        refresh = body.get("refresh_token")
        if not refresh:
            raise GoogleError(
                "Google sent no refresh token: remove ea at "
                "https://myaccount.google.com/permissions, then run `ea connect google` again"
            )
        name = token_secret(pending.account, pending.access)
        value = self._value(refresh, body)
        self._credentials.set_secret(name, value, pending.agents)
        self._record(name, "ok", None)
        if pending.access == "read":
            self._store.set_setting(
                f"google.email.{pending.account}", self._email(body)
            )
        self.on_connected()
        return self._account(pending.account)

    def _email(self, tokens: dict[str, object]) -> str:
        response = self._http.get(
            USERINFO_URL, headers={"Authorization": f"Bearer {tokens['access_token']}"}
        )
        if not response.is_success:
            return ""
        email: str = response.json().get("email", "")
        return email

    # -- tokens -------------------------------------------------------------

    def _value(self, refresh_token: object, body: dict[str, object]) -> str:
        expires = self._clock() + timedelta(
            seconds=int(str(body.get("expires_in", 3600)))
        )
        return json.dumps(
            {
                "refresh_token": refresh_token,
                "access_token": body["access_token"],
                "expires_at": expires.isoformat(),
                "scope": body.get("scope", ""),
            }
        )

    def _token_call(self, form: dict[str, str]) -> dict[str, object]:
        """Post to Google's token endpoint; a refusal is `reconnect`, an outage is not."""
        try:
            response = self._http.post(TOKEN_URL, data=form)
        except httpx.HTTPError as error:
            raise _UnreachableError("Google did not answer") from error
        if response.status_code >= 500:  # noqa: PLR2004 -- HTTP's server errors
            raise _UnreachableError("Google is not answering")
        if not response.is_success:
            raise GoogleError(response.json().get("error", "refused"))
        body: dict[str, object] = response.json()
        return body

    def _refresh(self, name: str) -> State:
        """Trade an account's refresh token for a new access token; keep the standing."""
        client = self._client()
        data: dict[str, str] = self._credentials.with_value(name, json.loads)
        try:
            body = self._token_call(
                {
                    "grant_type": "refresh_token",
                    "refresh_token": data["refresh_token"],
                    "client_id": client["client_id"],
                    "client_secret": client["client_secret"],
                }
            )
        except _UnreachableError as error:
            self._record(name, "unreachable", str(error))
            return "unreachable"
        except GoogleError as error:
            self._record(name, "reconnect", str(error))
            return "reconnect"
        self._credentials.set_secret(
            name,
            self._value(body.get("refresh_token", data["refresh_token"]), body),
            [],
        )
        self._record(name, "ok", None)
        return "ok"

    def tokens(self) -> list[str]:
        """The names of every connected token secret."""
        return [n for n in self._credentials.names() if _TOKEN_NAME.fullmatch(n)]

    def refresh_due(self) -> list[str]:
        """Refresh every access token that expires soon; returns the names refreshed."""
        refreshed: list[str] = []
        if not self.has_client():
            return refreshed
        now = self._clock()
        for name in self.tokens():
            expires = datetime.fromisoformat(
                self._credentials.with_value(
                    name, lambda v: json.loads(v)["expires_at"]
                )
            )
            standing = self._standing(name)
            if standing is not None and standing.state == "reconnect":
                continue  # only a new consent mends it; asking Google again is noise
            if expires - now < REFRESH_WITHIN and self._refresh(name) == "ok":
                refreshed.append(name)
        return refreshed

    async def run_forever(self, every: float) -> None:  # pragma: no cover -- the timer
        """Refresh what is due now and every `every` seconds, for the daemon's life."""
        import asyncio  # noqa: PLC0415 -- only the timer needs it
        import contextlib  # noqa: PLC0415

        while True:
            with contextlib.suppress(Exception):  # one bad pass must not end the timer
                await asyncio.to_thread(self.refresh_due)
            await asyncio.sleep(every)

    # -- standing -----------------------------------------------------------

    def _record(self, name: str, state: State, detail: str | None) -> None:
        match = _TOKEN_NAME.fullmatch(name)
        account = match["account"] if match else None
        before = account is not None and self.needs_reconnect(account)
        self._store.set_setting(
            f"google.state.{name}",
            json.dumps(
                {"state": state, "at": self._clock().isoformat(), "detail": detail}
            ),
        )
        if account is not None and self.needs_reconnect(account) != before:
            self.on_reconnect(account, not before)

    def needs_reconnect(self, account: str) -> bool:
        """Whether Google refused one of the account's tokens: only the principal can fix it."""
        return any(
            standing is not None and standing.state == "reconnect"
            for standing in (self._standing(token_secret(account, a)) for a in ACCESSES)
        )

    def reconnect_hold(self, secret: str) -> str | None:
        """Why a Google token secret may not be used now, or None when it may."""
        match = _TOKEN_NAME.fullmatch(secret)
        if match is None:
            return None
        standing = self._standing(secret)
        if standing is None or standing.state != "reconnect":
            return None
        return (
            f"Google no longer accepts {secret}: ask the principal to reconnect "
            f"account {match['account']} with `ea connect google`"
        )

    def _standing(self, name: str) -> TokenStanding | None:
        raw = self._store.setting(f"google.state.{name}")
        if raw is None or name not in self._credentials.names():
            return None
        data = json.loads(raw)
        match = _TOKEN_NAME.fullmatch(name)
        assert match is not None  # callers pass token names
        access: Access = "read" if match["access"] == "read" else "act"
        return TokenStanding(name, access, data["state"], data["at"], data["detail"])

    def _account(self, account: str) -> AccountStatus:
        return AccountStatus(
            account,
            self._store.setting(f"google.email.{account}") or None,
            self._standing(token_secret(account, "read")),
            self._standing(token_secret(account, "act")),
        )

    def accounts(self) -> list[str]:
        """The connected accounts, sorted."""
        found = {m["account"] for n in self.tokens() if (m := _TOKEN_NAME.fullmatch(n))}
        return sorted(found)

    def status(self) -> list[AccountStatus]:
        """Each account's last known standing; asks Google nothing."""
        return [self._account(a) for a in self.accounts()]

    def check(self, account: str | None = None) -> list[AccountStatus]:
        """Ask Google now whether each token still works (one account, or all).

        The standing is what `ea doctor` shows; no value is ever part of it.
        """
        wanted = [account] if account else self.accounts()
        unknown = [a for a in wanted if a not in self.accounts()]
        if unknown:
            raise GoogleError(
                f"no Google account {unknown[0]}: run `ea connect google`"
            )
        for name in self.tokens():
            match = _TOKEN_NAME.fullmatch(name)
            if match and match["account"] in wanted:
                self._refresh(name)
        return [self._account(a) for a in wanted]

    def verifier(self) -> str | None:
        """For the mail, calendar and drive features: None when a read token is ok."""
        try:
            statuses = self.status()
        except VaultError as error:
            return str(error)
        for status in statuses:
            if status.read is not None and status.read.state == "ok":
                return None
        return "connect Google: `ea connect google`"


class _UnreachableError(GoogleError):
    """Google could not be reached or is down; the token is not at fault."""


# -- calling Google's REST APIs (Gmail, Calendar, Drive) --------------------------

_RATE_REASONS = frozenset(
    {
        "rateLimitExceeded",
        "userRateLimitExceeded",
        "dailyLimitExceeded",
        "sharingRateLimitExceeded",
        "quotaExceeded",
    }
)
_DISABLED_REASONS = frozenset({"accessNotConfigured", "SERVICE_DISABLED"})
_AUTH_REASONS = frozenset({"authError", "insufficientPermissions", "forbidden"})
_MESSAGE_CAP = 200  # characters of Google's own error text we pass on


def _google_error(response: httpx.Response) -> tuple[str, str]:
    """(reason, message) in a Google error body: `{"error": {"message", "errors": [...]}}`."""
    try:
        error = response.json()["error"]
        reasons = error.get("errors") or [{}]
        reason = str(reasons[0].get("reason") or error.get("status") or "")
        return reason, str(error.get("message", ""))[:_MESSAGE_CAP]
    except (ValueError, KeyError, AttributeError, TypeError):
        return "", ""


class GoogleApi:
    """Authorised calls to one Google REST API, over a handed-in `httpx.Client`.

    The shared plumbing for the Gmail, Calendar and Drive adapters: every call carries
    the bearer token inside the credential it is handed, and every failure becomes a
    `ProviderError` whose kind says why (`auth`, `not_found`, `rate_limited`,
    `unavailable`, `failed`). `service` ("Gmail", "Calendar", "Drive") names the API in
    those messages, which never hold the credential.
    """

    def __init__(self, client: httpx.Client, service: str) -> None:
        """Call `service`'s API through `client` (a test hands one over a replay)."""
        self._client = client
        self.service = service

    def send(
        self,
        credential: str,
        method: str,
        url: str,
        *,
        params: Sequence[tuple[str, str]] | None = None,
        json: object = None,
    ) -> httpx.Response:
        """Call `url` as the credential's account; the successful response, or a `ProviderError`."""
        try:
            token = access_token_of(credential)
        except (ValueError, KeyError, TypeError):
            raise ProviderError(
                f"the stored {self.service} token is unreadable: ask the principal "
                "to run `ea connect google`",
                "auth",
            ) from None
        request = self._client.build_request(
            method,
            url,
            params=tuple(params or ()),
            json=json,
            headers={"Authorization": f"Bearer {token}"},
        )
        try:
            response = self._client.send(request)
        except httpx.HTTPError:
            raise ProviderError(
                f"{self.service} is unreachable", "unavailable"
            ) from None
        if response.is_success:
            return response
        raise self._failure(response)

    def json(
        self,
        credential: str,
        method: str,
        url: str,
        *,
        params: Sequence[tuple[str, str]] | None = None,
        json: object = None,
    ) -> Any:  # noqa: ANN401 -- Google's JSON: an object, by route
        """`send`, then the JSON in the answer (`{}` when it has none)."""
        response = self.send(credential, method, url, params=params, json=json)
        return response.json() if response.content else {}

    def _failure(self, response: httpx.Response) -> ProviderError:
        status = response.status_code
        reason, message = _google_error(response)
        service = self.service
        if status in (httpx.codes.NOT_FOUND, httpx.codes.GONE):
            return ProviderError(f"{service} has no such item", "not_found")
        if status == httpx.codes.TOO_MANY_REQUESTS or reason in _RATE_REASONS:
            wait = response.headers.get("retry-after")
            after = f", retry in {wait}s" if wait and wait.isdigit() else ""
            return ProviderError(
                f"{service} is rate limiting this account{after}", "rate_limited"
            )
        if reason in _DISABLED_REASONS:
            return ProviderError(
                f"the {service} API is not switched on for the OAuth client's project: {message}"
            )
        if status in (httpx.codes.UNAUTHORIZED, httpx.codes.FORBIDDEN):
            return ProviderError(
                f"{service} refused the token ({reason or status}): ask the principal "
                "to run `ea connect check`, then `ea connect google` if it says reconnect",
                "auth",
            )
        if status >= httpx.codes.INTERNAL_SERVER_ERROR:
            return ProviderError(f"{service} failed ({status})", "unavailable")
        return ProviderError(f"{service} refused the call: {message or status}")


class GoogleRest:
    """Authorised calls to one Google REST API, for the providers behind it.

    Gives a provider what every Google adapter needs: the bearer out of a token
    secret's value, one place that turns a Google error into a `ProviderError` (its kind
    says `auth`, `not_found`, `rate_limited`, `unavailable` or `failed`), and nothing
    that keeps or prints the credential. `product` names the API in messages.
    """

    def __init__(self, client: httpx.Client, product: str) -> None:
        """Make every call through `client` (a test hands one over a replay transport)."""
        self._client = client
        self._product = product

    def request(  # noqa: PLR0913, PLR0917 -- the pieces of one HTTP request
        self,
        credential: str,
        method: str,
        url: str,
        params: dict[str, str] | None = None,
        body: dict[str, Any] | None = None,
        content: bytes | None = None,
        content_type: str | None = None,
    ) -> httpx.Response:
        """Call `url` as the token's owner; the response, or a `ProviderError`."""
        try:
            bearer = access_token_of(credential)
        except (ValueError, KeyError, TypeError):
            raise ProviderError(
                f"the {self._product} token is unreadable: reconnect with "
                "`ea connect google`",
                "auth",
            ) from None
        headers = {"Authorization": f"Bearer {bearer}"}
        if content_type:
            headers["Content-Type"] = content_type
        try:
            response = self._client.send(
                self._client.build_request(
                    method,
                    url,
                    params=params,
                    json=body,
                    content=content,
                    headers=headers,
                )
            )
        except httpx.HTTPError:
            raise ProviderError(
                f"{self._product} is unreachable", "unavailable"
            ) from None
        if response.is_success:
            return response
        raise self._failure(response)

    def _failure(self, response: httpx.Response) -> ProviderError:
        """The `ProviderError` for a refused call."""
        status = response.status_code
        reason, message = _google_error(response)
        if status == HTTPStatus.UNAUTHORIZED or reason in _AUTH_REASONS:
            return ProviderError(
                f"Google refused the {self._product} token: the principal may need "
                "to run `ea connect google` again",
                "auth",
            )
        if status == HTTPStatus.NOT_FOUND:
            return ProviderError(f"{self._product} has no such item", "not_found")
        if status == HTTPStatus.TOO_MANY_REQUESTS or reason in _RATE_REASONS:
            wait = response.headers.get("retry-after")
            after = f", retry in {wait}s" if wait and wait.isdigit() else ""
            return ProviderError(
                f"Google is rate limiting {self._product}{after}", "rate_limited"
            )
        if status >= HTTPStatus.INTERNAL_SERVER_ERROR:
            return ProviderError(f"{self._product} failed ({status})", "unavailable")
        return ProviderError(
            f"{self._product} refused the call: {message or reason or status}"
        )
