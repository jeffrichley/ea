"""Secrets: the vault, grants, one granted use through `ea mail search`, and its log."""

import json
import sqlite3

import pytest
from alembic import command

from ea import drive_cli
from ea.calendar_cli import calendar_app
from ea.credentials import VERBS, Tag
from ea.mail import FakeMailProvider, MailBody, MailMeta, MailProvider
from ea.setup import assistant_settings
from ea.store import alembic_config, migrate
from ea.vault import Vault, VaultError
from helpers import FakeKeyStore

VALUE = "s3cr3t-token-VALUE-9f2c"
INBOX = [
    MailBody(
        MailMeta("m1", "ada@example.com", "Lunch", "2026-01-01", 120), text="body one"
    ),
    MailBody(
        MailMeta("m2", "bob@example.com", "Invoice", "2026-01-02", 340), text="body two"
    ),
]


@pytest.fixture
def mail():
    return FakeMailProvider(messages=list(INBOX))


@pytest.fixture
def keys():
    return FakeKeyStore()


@pytest.fixture
def box(make_daemon, agent_cli, tmp_path, mail, keys):
    """A daemon with two agent homes, and runners for the principal and each agent."""
    for agent in ("assistant", "scout"):
        (tmp_path / "agents" / agent).mkdir(parents=True)
    daemon = make_daemon(mail=mail, keys=keys)
    features = daemon.app.state.features
    features.verifiers["mail"] = lambda: (
        None
    )  # these tests are about secrets, not set-up
    features.turn_on("mail")

    class Box:
        def __init__(self):
            self.daemon = daemon
            self.principal = agent_cli(daemon)
            self.vault_file = tmp_path / "ea-home" / "vault.enc"

        def agent(self, name):
            session = daemon.tokens.issue(
                name, daemon.store.create_thread("t", "assistant").id
            )
            return agent_cli(daemon, session)

        def store_secret(self, name="mail-pepper", agents=("assistant",), value=VALUE):
            args = [x for a in agents for x in ("--for", a)]
            return self.principal("secret", "set", name, *args, input=value + "\n")

        def uses(self):
            return daemon.app.state.credentials.uses()

    return Box()


def test_set_stores_the_value_encrypted_in_the_vault_file(box):
    result = box.store_secret()

    assert result.exit_code == 0, result.output
    assert box.vault_file.exists()
    assert VALUE.encode() not in box.vault_file.read_bytes()


def test_the_vault_opens_only_with_the_key_in_the_key_store(box, keys):
    box.store_secret()

    assert Vault(box.vault_file, keys).names() == ["mail-pepper"]
    with pytest.raises(VaultError):
        Vault(box.vault_file, FakeKeyStore()).names()


def test_an_agent_session_cannot_set_a_secret(box):
    result = box.agent("assistant")(
        "secret", "set", "mail-pepper", "--for", "assistant", input=VALUE + "\n"
    )

    assert result.exit_code == 4
    assert not box.vault_file.exists()


def test_the_daemon_refuses_an_agents_token_on_the_set_route(box):
    session = box.daemon.tokens.issue("assistant", None)

    response = box.daemon.client.post(
        "/secrets",
        headers={"Authorization": f"Bearer {session.token}"},
        json={"name": "mail-pepper", "value": VALUE, "agents": ["assistant"]},
    )

    assert response.status_code == 403
    assert not box.vault_file.exists()


def test_set_needs_an_agent_to_grant_to(box):
    result = box.principal("secret", "set", "mail-pepper", input=VALUE + "\n")

    assert result.exit_code == 2
    assert not box.vault_file.exists()


def test_a_new_secret_is_granted_only_to_the_agents_named(box):
    box.store_secret(agents=("scout",))

    granted = json.loads(box.principal("secret", "grants", "--json").output)

    assert granted == {"mail-pepper": ["scout"]}


def test_set_refuses_an_agent_with_no_home(box):
    result = box.store_secret(agents=("nobody",))

    assert result.exit_code == 2
    assert not box.vault_file.exists()


def test_an_agent_lists_every_name_but_only_its_own_grants(box):
    box.store_secret("mail-pepper", agents=("assistant",))
    box.store_secret("mail-work", agents=("scout",))

    names = json.loads(box.agent("assistant")("secret", "list", "--json").output)
    own = json.loads(box.agent("assistant")("secret", "grants", "--json").output)

    assert names == ["mail-pepper", "mail-work"]
    assert own == {"mail-pepper": ["assistant"]}


def test_no_secret_verb_shows_a_value_and_there_is_no_get(box):
    box.store_secret()

    shown = [
        box.principal("secret", "list").output,
        box.principal("secret", "grants").output,
        box.agent("assistant")("secret", "list").output,
        box.agent("assistant")("secret", "grants").output,
    ]
    get = box.agent("assistant")("secret", "get", "mail-pepper")

    assert all(VALUE not in out for out in shown)
    assert get.exit_code == 2


def test_a_granted_agent_searches_mail_and_gets_metadata_only(box, mail):
    box.store_secret()

    result = box.agent("assistant")(
        "mail", "search", "--account", "pepper", "invoice", "--json"
    )

    assert result.exit_code == 0, result.output
    found = json.loads(result.output)
    assert found == [
        {
            "id": "m2",
            "sender": "bob@example.com",
            "subject": "Invoice",
            "date": "2026-01-02",
            "size": 340,
        }
    ]
    assert mail.seen == [VALUE]  # the provider got the value, the agent did not
    assert VALUE not in result.output


@pytest.mark.parametrize("granted_to", [("scout",), None])
def test_an_ungranted_or_missing_secret_is_refused_with_exit_4(box, mail, granted_to):
    if granted_to:
        box.store_secret(agents=granted_to)

    result = box.agent("assistant")("mail", "search", "--account", "pepper")

    assert result.exit_code == 4
    assert mail.seen == []  # no provider call was made


def test_a_provider_that_rejects_the_credential_fails_with_exit_1(box, mail):
    mail.credential = "something-else"
    box.store_secret()

    result = box.agent("assistant")("mail", "search", "--account", "pepper")

    assert result.exit_code == 1


def test_every_use_is_logged_with_its_tag_and_outcome(box):
    box.store_secret(agents=("assistant",))

    box.agent("assistant")("mail", "search", "--account", "pepper")
    box.agent("scout")("mail", "search", "--account", "pepper")
    box.agent("assistant")("mail", "search", "--account", "nope")

    rows = [
        (u["agent"], u["secret"], u["verb"], u["tag"], u["outcome"]) for u in box.uses()
    ]
    assert rows == [
        ("assistant", "mail-pepper", "mail search", "read", "ok"),
        ("scout", "mail-pepper", "mail search", "read", "ungranted"),
        ("assistant", "mail-nope", "mail search", "read", "missing"),
    ]
    assert all(u["at"] for u in box.uses())


def test_the_value_appears_nowhere_ea_records(box):
    box.store_secret()
    outputs = [
        box.agent("assistant")("mail", "search", "--account", "pepper").output,
        box.agent("scout")("mail", "search", "--account", "pepper").output,
        box.agent("assistant")("secret", "list").output,
        box.principal("secret", "grants").output,
    ]
    box.daemon.store.engine.dispose()  # flush the WAL into the file

    db = sqlite3.connect(box.daemon.store.engine.url.database)
    dump = "\n".join(db.iterdump())
    db.close()
    pushed = repr(box.daemon.pushed())
    thread_log = json.dumps(
        [
            box.daemon.client.get(f"/threads/{t['id']}/items").json()
            for t in box.daemon.client.get("/threads").json()
        ]
    )

    assert not [
        where
        for where, text in {
            "daemon store": dump,
            "push": pushed,
            "thread log": thread_log,
            "output": "\n".join(outputs),
        }.items()
        if VALUE in text
    ]


def test_every_provider_verb_is_tagged_in_one_place():
    verbs = {"mail " + name for name in vars(MailProvider) if not name.startswith("_")}
    verbs |= set(drive_cli.MAY)
    verbs |= {f"calendar {c.name}" for c in calendar_app.registered_commands}

    assert verbs == set(VERBS)
    assert set(VERBS.values()) <= set(Tag)
    assert VERBS["mail send"] is Tag.OUTBOUND


def test_every_home_denies_the_vault_its_key_and_environment_dumps():
    deny = assistant_settings()["permissions"]["deny"]

    for rule in (
        "Read(**/vault.enc*)",
        "Read(**/vault.key*)",
        "Bash(security:*)",
        "Bash(env:*)",
        "Bash(printenv:*)",
        "Read(/proc/*/environ)",
    ):
        assert rule in deny


def test_whoami_lists_the_secret_and_mail_verbs_an_agent_may_run(box):
    info = json.loads(box.agent("assistant")("whoami", "--json").output)

    assert {"secret list|grants", "mail search"} <= set(info["may"])


def test_the_secrets_tables_upgrade_from_the_previous_revision(tmp_path):
    db = tmp_path / "ea.db"
    command.upgrade(alembic_config(db), "0017")

    migrate(db)

    tables = {
        name
        for (name,) in sqlite3.connect(db).execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        )
    }
    assert {"secret_grants", "secret_uses", "secret_meta"} <= tables
