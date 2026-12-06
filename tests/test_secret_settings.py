"""Secrets in Settings: grants the principal changes, the usage log, the 90-day flag."""

from datetime import UTC, datetime, timedelta

import pytest

from ea.mail import FakeMailProvider, MailBody, MailMeta

VALUE = "s3cr3t-token-VALUE-9f2c"
START = datetime(2026, 1, 1, tzinfo=UTC)


class Clock:
    """A clock the test moves."""

    def __init__(self):
        self.now = START

    def __call__(self):
        return self.now


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def daemon(make_daemon, tmp_path, clock):
    for agent in ("assistant", "scout"):
        (tmp_path / "agents" / agent).mkdir(parents=True)
    mail = FakeMailProvider(
        messages=[MailBody(MailMeta("m1", "a@example.com", "Hi", "2026-01-01", 1), "x")]
    )
    running = make_daemon(clock=clock, mail=mail)
    features = running.app.state.features
    features.verifiers["mail"] = lambda: None  # about secrets, not set-up
    features.turn_on("mail")
    return running


@pytest.fixture
def agent_token(daemon):
    def token(name):
        thread = daemon.store.create_thread("t", "assistant")
        return {"Authorization": f"Bearer {daemon.tokens.issue(name, thread.id).token}"}

    return token


def put(daemon, name="mail-pepper", agents=("assistant",)):
    response = daemon.client.post(
        "/secrets", json={"name": name, "value": VALUE, "agents": list(agents)}
    )
    assert response.status_code == 200
    return response


def search(daemon, agent_token, agent="assistant", account="pepper"):
    return daemon.client.get(
        f"/agent/mail/search?account={account}&query=hi", headers=agent_token(agent)
    )


def secrets(daemon):
    return {s["name"]: s for s in daemon.client.get("/secrets").json()}


def test_the_principal_adds_an_agent_to_a_secrets_grants(daemon, agent_token):
    put(daemon)

    added = daemon.client.post("/secrets/mail-pepper/grants", json={"agent": "scout"})

    assert added.status_code == 204
    assert secrets(daemon)["mail-pepper"]["agents"] == ["assistant", "scout"]
    assert search(daemon, agent_token, "scout").status_code == 200


def test_removing_a_grant_refuses_that_agents_next_use(daemon, agent_token):
    put(daemon)
    assert search(daemon, agent_token).status_code == 200

    removed = daemon.client.delete("/secrets/mail-pepper/grants/assistant")

    assert removed.status_code == 204
    assert secrets(daemon)["mail-pepper"]["agents"] == []
    assert search(daemon, agent_token).status_code == 403


def test_a_grant_to_an_unknown_secret_or_agent_is_refused(daemon):
    put(daemon)

    unknown_secret = daemon.client.post("/secrets/nope/grants", json={"agent": "scout"})
    unknown_agent = daemon.client.post(
        "/secrets/mail-pepper/grants", json={"agent": "nobody"}
    )

    assert unknown_secret.status_code == 404
    assert unknown_agent.status_code == 422


def test_an_agent_cannot_change_grants_read_the_log_or_list_agents(daemon, agent_token):
    put(daemon)
    headers = agent_token("assistant")

    responses = [
        daemon.client.post(
            "/secrets/mail-pepper/grants", json={"agent": "scout"}, headers=headers
        ),
        daemon.client.delete("/secrets/mail-pepper/grants/assistant", headers=headers),
        daemon.client.get("/secrets/uses", headers=headers),
        daemon.client.get("/secrets/agents", headers=headers),
    ]

    assert [r.status_code for r in responses] == [403, 403, 403, 403]
    assert secrets(daemon)["mail-pepper"]["agents"] == ["assistant"]


def test_the_principal_lists_the_agents_a_secret_can_be_granted_to(daemon):
    assert daemon.client.get("/secrets/agents").json() == ["assistant", "scout"]


def test_the_usage_log_filters_by_agent_and_secret_and_shows_no_value(
    daemon, agent_token
):
    put(daemon, "mail-pepper", ("assistant",))
    put(daemon, "mail-work", ("scout",))
    search(daemon, agent_token, "assistant", "pepper")
    search(daemon, agent_token, "scout", "pepper")  # refused: logged too
    search(daemon, agent_token, "scout", "work")

    everything = daemon.client.get("/secrets/uses")
    by_agent = daemon.client.get("/secrets/uses?agent=scout").json()
    by_secret = daemon.client.get("/secrets/uses?secret=mail-pepper").json()
    both = daemon.client.get("/secrets/uses?agent=scout&secret=mail-pepper").json()

    assert len(everything.json()) == 3
    assert {(u["agent"], u["secret"]) for u in by_agent} == {
        ("scout", "mail-pepper"),
        ("scout", "mail-work"),
    }
    assert {u["secret"] for u in by_secret} == {"mail-pepper"}
    assert [(u["agent"], u["outcome"]) for u in both] == [("scout", "ungranted")]
    assert VALUE not in everything.text


def test_a_secret_unused_for_90_days_is_flagged(daemon, clock):
    put(daemon)

    clock.now = START + timedelta(days=89)
    assert secrets(daemon)["mail-pepper"]["stale"] is False

    clock.now = START + timedelta(days=90)
    assert secrets(daemon)["mail-pepper"]["stale"] is True


def test_a_use_resets_the_90_days_and_shows_when_it_happened(
    daemon, agent_token, clock
):
    put(daemon)
    clock.now = START + timedelta(days=80)
    search(daemon, agent_token)

    clock.now = START + timedelta(days=150)
    listed = secrets(daemon)["mail-pepper"]

    assert listed["stale"] is False
    assert listed["last_used"].startswith("2026-03-22")  # day 80
    clock.now = START + timedelta(days=171)
    assert secrets(daemon)["mail-pepper"]["stale"] is True


def test_a_refused_use_does_not_keep_a_secret_fresh(daemon, agent_token, clock):
    put(daemon, agents=("scout",))
    clock.now = START + timedelta(days=60)
    assert search(daemon, agent_token, "assistant").status_code == 403

    clock.now = START + timedelta(days=90)

    assert secrets(daemon)["mail-pepper"]["stale"] is True
