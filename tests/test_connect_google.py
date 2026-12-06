"""`ea connect google`: the OAuth client, one consent per access, refresh, checks, features."""

import base64
import hashlib
import json
import socket
import sqlite3
import threading
import webbrowser
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from alembic import command

from ea import connect_cli
from ea import google as google_module
from ea.credentials import SecretRefusedError
from ea.store import alembic_config, migrate
from helpers import FakeGoogle, ManualClock

# Enter x4 for the client steps, then the client, the account, who reads, no act, no more.
CLIENT = "\n\n\n\ncid-1.apps.example\nclient-SECRET-7\n"
ACCOUNT = "me\nassistant\nn\nn\n"
WITH_ACT = "me\nassistant\ny\nscout\nn\n"
SECRETS = ("refresh-0", "access-1", "client-SECRET-7")


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


@pytest.fixture(autouse=True)
def cli_port(monkeypatch):
    """The CLI's fixed port, moved to a free one so tests never fight over it."""
    port = free_port()
    monkeypatch.setattr(google_module, "CLI_PORT", port)
    return port


@pytest.fixture
def google():
    return FakeGoogle()


@pytest.fixture
def clock():
    return ManualClock()


@pytest.fixture
def browser(monkeypatch, google):
    """A fake browser: reads the consent address and sends the redirect back, or denies."""

    class Browser:
        answer = "approve"
        opened: list[dict[str, str]] = []

    def opened(url: str) -> bool:
        query = {k: v[0] for k, v in parse_qs(urlparse(url).query).items()}
        Browser.opened.append(query)
        google.asked(query["scope"])
        reply = (
            {"code": f"code-{len(Browser.opened)}", "state": query["state"]}
            if Browser.answer == "approve"
            else {"error": "access_denied", "state": query["state"]}
        )
        threading.Thread(
            target=httpx.get, args=(query["redirect_uri"],), kwargs={"params": reply}
        ).start()
        return True

    Browser.opened = []
    monkeypatch.setattr(webbrowser, "open", opened)
    return Browser


@pytest.fixture
def box(make_daemon, agent_cli, tmp_path, google, clock, browser):
    for agent in ("assistant", "scout"):
        (tmp_path / "agents" / agent).mkdir(parents=True)
    daemon = make_daemon(clock=clock, google_transport=google.transport)

    class Box:
        def __init__(self):
            self.daemon = daemon
            self.principal = agent_cli(daemon)
            self.credentials = daemon.app.state.credentials
            self.features = daemon.app.state.features
            self.oauth = daemon.app.state.google
            self.google = google

        def agent(self):
            thread = daemon.store.create_thread("t", "assistant")
            return agent_cli(daemon, daemon.tokens.issue("assistant", thread.id))

        def connect(self, answers=CLIENT + ACCOUNT):
            return self.principal("connect", "google", input=answers)

        def token(self, name):
            return json.loads(self.credentials.with_value(name, str))

        def status(self):
            return json.loads(self.principal("connect", "status", "--json").output)

    return Box()


def test_connect_walks_the_client_set_up_and_keeps_it_in_the_vault(box):
    result = box.connect()

    assert result.exit_code == 0, result.output
    assert "google-client" in box.credentials.names()
    assert box.credentials.grants()["google-client"] == []


def test_a_client_already_stored_is_not_asked_for_again(box):
    box.connect()

    again = box.connect(ACCOUNT)

    assert again.exit_code == 0, again.output
    assert len(box.google.forms()) == 2


def test_the_walk_through_shows_the_redirect_the_cli_listens_on(box, cli_port):
    result = box.connect()

    assert f"http://127.0.0.1:{cli_port}/" in result.output


def test_the_daemon_serves_the_same_walk_through_for_the_pwa(box, cli_port):
    steps = box.daemon.client.get("/connect/google").json()["client_steps"]

    assert any(
        f"http://127.0.0.1:{cli_port}/" in line for s in steps for line in s["lines"]
    )


def test_the_consent_redirects_to_the_fixed_localhost_address(box, browser, cli_port):
    box.connect()

    assert browser.opened[0]["redirect_uri"] == f"http://127.0.0.1:{cli_port}/"


def test_a_port_already_in_use_is_refused_before_anything_is_asked(
    box, browser, cli_port
):
    with socket.socket() as held:
        held.bind(("127.0.0.1", cli_port))
        held.listen()

        result = box.connect()

    assert result.exit_code == 1
    assert str(cli_port) in result.output
    assert browser.opened == []
    assert "google-client" not in box.credentials.names()


def test_one_consent_stores_a_read_token_granted_to_the_named_agents(box):
    box.connect()

    assert box.credentials.grants()["google-me-read"] == ["assistant"]
    assert box.token("google-me-read")["refresh_token"] == "refresh-0"
    assert len(box.credentials.grants()) == 2  # the client and the read token


def test_read_and_act_are_separate_secrets_with_their_own_scopes_and_grants(box):
    box.connect(CLIENT + WITH_ACT)

    grants = box.credentials.grants()
    scopes = {
        n: box.token(n)["scope"].split() for n in ("google-me-read", "google-me-act")
    }

    assert grants["google-me-read"] == ["assistant"]
    assert grants["google-me-act"] == ["scout"]
    assert not any("send" in s or "modify" in s for s in scopes["google-me-read"])
    assert any(s.endswith("gmail.send") for s in scopes["google-me-act"])


def test_each_consent_asks_for_offline_access_with_a_pkce_challenge(box, browser):
    box.connect()

    asked = browser.opened[0]
    verifier = box.google.forms()[0]["code_verifier"]
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())

    assert asked["access_type"] == "offline"
    assert asked["code_challenge"] == challenge.rstrip(b"=").decode()
    assert box.google.forms()[0]["client_secret"] == "client-SECRET-7"


def test_a_second_account_is_a_second_pair_of_secrets(box):
    box.connect()
    box.connect("you\nscout\nn\nn\n")

    assert {s["account"] for s in box.status()} == {"me", "you"}


def test_the_account_shows_the_email_it_consented_as(box):
    box.connect()

    assert box.status()[0]["email"] == "ada@example.com"


def test_a_consent_with_a_box_left_unticked_stores_nothing(box, google):
    google.grant = ["openid", "email"]

    result = box.connect()

    assert result.exit_code == 1
    assert "google-me-read" not in box.credentials.names()


def test_no_refresh_token_from_google_stores_nothing(box, google):
    google.refresh_token = None

    result = box.connect()

    assert result.exit_code == 1
    assert "google-me-read" not in box.credentials.names()


def test_a_denied_consent_stores_nothing(box, browser):
    browser.answer = "deny"

    result = box.connect()

    assert result.exit_code == 1
    assert "google-me-read" not in box.credentials.names()


def test_no_answer_in_time_stores_nothing(box, monkeypatch):
    monkeypatch.setattr(connect_cli, "CONSENT_WAIT_SECONDS", 0.05)
    monkeypatch.setattr(webbrowser, "open", lambda url: True)

    result = box.connect()

    assert result.exit_code == 1
    assert "google-me-read" not in box.credentials.names()


def test_a_bad_account_name_is_refused(box):
    result = box.connect(CLIENT + "My Account\nassistant\n")

    assert result.exit_code == 2


def test_a_consent_state_works_once(box):
    box.connect()
    state = box.daemon.client.post(
        "/connect/google/begin",
        json={"account": "me", "access": "read", "redirect_uri": "http://127.0.0.1:1/"},
    ).json()["state"]
    finish = {"state": state, "code": "x"}

    first = box.daemon.client.post("/connect/google/finish", json=finish)
    second = box.daemon.client.post("/connect/google/finish", json=finish)

    assert first.status_code == 200
    assert second.status_code == 502
    assert len(box.google.forms()) == 2  # the second never reached Google


def test_an_agent_cannot_connect_or_check(box):
    box.connect()
    agent = box.agent()

    assert agent("connect", "google").exit_code == 4
    assert agent("connect", "check").exit_code == 4
    assert agent("connect", "status").exit_code == 4


def test_the_daemon_refuses_an_agents_token_on_the_connect_routes(box):
    session = box.daemon.tokens.issue("assistant", None)

    response = box.daemon.client.put(
        "/connect/google/client",
        headers={"Authorization": f"Bearer {session.token}"},
        json={"client_id": "x", "client_secret": "y"},
    )

    assert response.status_code == 403
    assert "google-client" not in box.credentials.names()


def test_a_token_near_its_end_is_refreshed_with_no_agent_involved(box, clock):
    box.connect()
    before = box.token("google-me-read")["access_token"]

    clock.advance(3600 - 300)
    refreshed = box.oauth.refresh_due()

    assert refreshed == ["google-me-read"]
    assert box.token("google-me-read")["access_token"] != before
    assert box.token("google-me-read")["refresh_token"] == "refresh-0"


def test_a_fresh_token_is_left_alone(box, clock):
    box.connect()
    clock.advance(600)

    assert box.oauth.refresh_due() == []
    assert len(box.google.forms()) == 1


def test_a_refused_refresh_marks_the_account_to_reconnect(box, google, clock):
    box.connect()
    google.revoked = True

    clock.advance(3500)
    box.oauth.refresh_due()

    assert box.status()[0]["read"]["state"] == "reconnect"


def test_an_outage_is_not_a_reconnect(box, google, clock):
    box.connect()
    google.down = True

    clock.advance(3500)
    box.oauth.refresh_due()

    assert box.status()[0]["read"]["state"] == "unreachable"


def test_check_asks_google_and_passes_a_working_token(box):
    box.connect()

    result = box.principal("connect", "check")

    assert result.exit_code == 0, result.output
    assert "read ok" in result.output
    assert len(box.google.forms()) == 2


def test_check_fails_for_a_revoked_token(box, google):
    box.connect()
    google.revoked = True

    result = box.principal("connect", "check", "me")

    assert result.exit_code == 1
    assert "reconnect" in result.output


def test_check_of_an_unknown_account_is_refused(box):
    box.connect()

    assert box.principal("connect", "check", "nobody").exit_code == 2


def test_no_command_or_route_shows_a_token_or_the_client_secret(box, google):
    outputs = [box.connect().output]
    outputs += [box.principal("connect", c).output for c in ("status", "check")]
    outputs += [box.daemon.client.get("/connect/google").text]
    outputs += [box.principal("secret", "list").output]
    outputs += [box.principal("secret", "grants").output]

    assert not [s for s in SECRETS for out in outputs if s in out]
    assert google.issued  # the leak scan ran against a real connection


def test_the_vault_file_holds_no_token_in_the_clear(box, tmp_path):
    box.connect()

    blob = (tmp_path / "ea-home" / "vault.enc").read_bytes()

    assert not [s.encode() for s in SECRETS if s.encode() in blob]


def test_calendar_and_drive_go_pending_to_on_once_google_is_connected(box):
    for name in ("mail", "calendar", "drive"):
        box.principal("feature", "on", name)
    names = ("mail", "calendar", "drive")
    before = {f.name: f.state for f in box.features.all() if f.name in names}

    box.connect()

    after = {f.name: f.state for f in box.features.all() if f.name in names}
    assert set(before.values()) == {"pending"}
    assert set(after.values()) == {"on"}


def test_a_feature_the_principal_left_off_stays_off(box):
    box.principal("feature", "on", "calendar")

    box.connect()

    states = {f.name: f.state for f in box.features.all()}
    assert states["calendar"] == "on"
    assert states["drive"] == "off"


def test_turning_a_feature_on_after_connecting_verifies_against_google(box):
    box.connect()

    box.principal("feature", "on", "drive")

    assert box.features.get("drive").state == "on"


def test_a_revoked_connection_does_not_verify_a_feature(box, google):
    box.connect()
    google.revoked = True
    box.principal("connect", "check")

    box.principal("feature", "on", "drive")

    assert box.features.get("drive").state == "pending"


def test_connecting_never_turns_a_working_feature_off(box, google):
    box.connect()
    box.principal("feature", "on", "mail")
    google.revoked = True
    box.principal("connect", "check")

    assert box.features.get("mail").state == "on"


def test_the_github_check_passes_when_gh_is_logged_in(box, fake_gh):
    assert box.principal("connect", "github").exit_code == 0


def test_the_github_check_fails_with_exit_1_when_gh_is_not_logged_in(box, fake_gh):
    fake_gh(logged_in=False)

    assert box.principal("connect", "github").exit_code == 1


def test_the_github_check_fails_with_exit_1_when_gh_is_missing(box, fake_gh):
    fake_gh(installed=False)

    assert box.principal("connect", "github").exit_code == 1


def test_an_agent_cannot_run_the_github_check(box):
    assert box.agent()("connect", "github").exit_code == 4


def test_feature_setup_connects_google_inline_for_a_yes_and_leaves_a_no_off(box):
    answers = "y\nn\nn\nn\n" + CLIENT + ACCOUNT

    result = box.principal("feature", "setup", input=answers)

    assert result.exit_code == 0, result.output
    assert box.features.get("mail").state == "on"
    assert box.features.get("calendar").state == "off"
    assert box.features.get("drive").state == "off"
    assert box.features.get("offsite-backup").state == "off"


def test_feature_setup_a_denied_consent_leaves_the_feature_pending_and_exits_1(
    box, browser
):
    browser.answer = "deny"

    result = box.principal("feature", "setup", input="y\nn\nn\nn\n" + CLIENT + ACCOUNT)

    assert result.exit_code == 1
    assert box.features.get("mail").state == "pending"


def test_feature_setup_all_no_asks_nothing_of_google(box):
    result = box.principal("feature", "setup", input="n\nn\nn\nn\n")

    assert result.exit_code == 0, result.output
    assert "google-client" not in box.credentials.names()


def test_feature_setup_shows_the_recovery_key_once_when_it_makes_the_vault(box):
    first = box.principal("feature", "setup", input="y\nn\nn\nn\n" + CLIENT + ACCOUNT)
    second = box.principal("feature", "setup", input="n\nn\nn\n" + "n\n")

    assert "recovery key:" in first.output
    assert "recovery key:" not in second.output


def test_an_agent_cannot_run_feature_setup(box):
    assert box.agent()("feature", "setup").exit_code == 3


# -- the reconnect card (#149) ---------------------------------------------------


def _cards(box):
    return box.daemon.app.state.ledger.home_notices()


def _use(box, secret="google-me-read"):
    return box.credentials.use("assistant", secret, "mail search", lambda cred: cred)


def _revoke(box, clock):
    box.google.revoked = True
    clock.advance(3500)
    box.oauth.refresh_due()


def test_a_revoked_account_raises_one_reconnect_card(box, clock):
    box.connect()

    _revoke(box, clock)

    [card] = _cards(box)
    assert card.card_key == "google:me"
    assert card.routine_id is None  # not a routine's card
    assert card.kind == "reconnect"


def test_repeated_failures_do_not_stack_cards(box, clock):
    box.connect()
    _revoke(box, clock)

    for _ in range(3):
        clock.advance(600)
        box.oauth.refresh_due()
        box.principal("connect", "check", "me")

    assert len(_cards(box)) == 1
    assert len(box.google.forms()) == 5  # the consent, the refusal, three checks


def test_a_dismissed_card_does_not_come_back_by_itself(box, clock):
    box.connect()
    _revoke(box, clock)
    box.daemon.app.state.ledger.mark_seen(_cards(box)[0].id)

    clock.advance(600)
    box.oauth.refresh_due()
    box.principal("connect", "check", "me")

    assert _cards(box) == []


def test_an_outage_raises_no_card(box, google, clock):
    box.connect()
    google.down = True

    clock.advance(3500)
    box.oauth.refresh_due()

    assert _cards(box) == []


def test_read_and_act_both_revoked_are_one_card(box, google, clock):
    box.connect(CLIENT + WITH_ACT)
    google.revoked = True

    clock.advance(3500)
    box.oauth.refresh_due()

    assert len(_cards(box)) == 1


def test_two_accounts_get_a_card_each(box, google, clock):
    box.connect()
    box.connect("you\nassistant\nn\nn\n")
    google.revoked = True

    clock.advance(3500)
    box.oauth.refresh_due()

    assert {c.card_key for c in _cards(box)} == {"google:me", "google:you"}


def test_a_call_on_a_revoked_secret_is_refused_naming_the_reconnect_and_logged(
    box, clock
):
    box.connect()
    _revoke(box, clock)

    with pytest.raises(SecretRefusedError) as refused:
        _use(box)

    assert refused.value.outcome == "reconnect"
    assert "ea connect google" in str(refused.value)
    assert box.credentials.uses()[-1]["outcome"] == "reconnect"


def test_calls_failing_on_a_revoked_secret_leave_the_one_card(box, clock):
    box.connect()
    _revoke(box, clock)

    for _ in range(3):
        with pytest.raises(SecretRefusedError):
            _use(box)

    assert len(_cards(box)) == 1


def test_a_revoked_secret_does_not_tell_an_ungranted_agent_anything_new(box, clock):
    box.connect()
    _revoke(box, clock)

    with pytest.raises(SecretRefusedError) as refused:
        box.credentials.use("scout", "google-me-read", "mail search", str)

    assert refused.value.outcome == "ungranted"


def test_reconnecting_clears_the_card_and_the_refusal(box, clock):
    box.connect()
    _revoke(box, clock)
    box.google.revoked = False

    result = box.connect(ACCOUNT)

    assert result.exit_code == 0, result.output
    assert _cards(box) == []
    assert _use(box)
    assert box.credentials.uses()[-1]["outcome"] == "ok"


def test_a_check_that_finds_the_token_working_again_clears_the_card(box, clock):
    box.connect()
    _revoke(box, clock)
    box.google.revoked = False

    box.principal("connect", "check", "me")

    assert _cards(box) == []


def test_a_new_revocation_after_reconnecting_raises_a_new_card(box, clock):
    box.connect()
    _revoke(box, clock)
    box.google.revoked = False
    box.connect(ACCOUNT)

    _revoke(box, clock)

    assert len(_cards(box)) == 1


def test_the_card_and_the_refusal_show_no_token(box, clock):
    box.connect()
    _revoke(box, clock)

    with pytest.raises(SecretRefusedError) as refused:
        _use(box)

    shown = [str(refused.value), *(c.gist for c in _cards(box))]
    assert not any(s in text for s in SECRETS for text in shown)


def test_a_reconnect_card_made_before_it_had_its_own_key_moves_to_it(tmp_path):
    """The store upgrades from 0021, where the card key rode in the routine_id column."""
    db = tmp_path / "ea.db"
    command.upgrade(alembic_config(db), "0021")
    with sqlite3.connect(db) as conn:
        conn.executemany(
            "INSERT INTO notices (id, agent, gist, urgent, created_at, routine_id, count, kind)"
            " VALUES (?, 'assistant', 'g', 0, 't', ?, 1, ?)",
            [
                ("c1", "google:me", "reconnect"),
                ("c2", "routine-1", "failure"),
            ],
        )

    migrate(db)

    with sqlite3.connect(db) as conn:
        rows = conn.execute(
            "SELECT id, routine_id, card_key FROM notices ORDER BY id"
        ).fetchall()
    assert rows == [("c1", None, "google:me"), ("c2", "routine-1", None)]
    command.check(alembic_config(db))
