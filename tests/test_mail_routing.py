"""Which provider and which secret an account's mail verbs use.

Pepper's account holds an AgentMail key (`mail-pepper`); the principal's holds Google
tokens (`google-<account>-read|act`). One daemon serves both, by the secrets that exist.
"""

import json

import pytest

from ea import exitcodes
from ea.mail import FakeMailProvider
from helpers import FakeKeyStore, gmail_mailbox, unmarked

TOKEN = json.dumps({"access_token": "ya29.token-VALUE"})


@pytest.fixture
def mailboxes(make_daemon, agent_cli, tmp_path):
    """`mailboxes(*secrets)`: pepper on a fake AgentMail, plus those Google secrets."""

    def build(*google_secrets):
        (tmp_path / "agents" / "assistant").mkdir(parents=True, exist_ok=True)
        pepper = FakeMailProvider()
        daemon = make_daemon(
            mail=pepper, gmail=gmail_mailbox("inbox"), keys=FakeKeyStore()
        )
        features = daemon.app.state.features
        features.verifiers["mail"] = lambda: None
        features.turn_on("mail")
        for name, value in [
            ("mail-pepper", "am-key"),
            *[(g, TOKEN) for g in google_secrets],
        ]:
            agent_cli(daemon)(
                "secret", "set", name, "--for", "assistant", input=value + "\n"
            )

        class Box:
            def run(self, account, *args):
                thread = daemon.store.create_thread("t", "assistant").id
                session = daemon.tokens.issue("assistant", thread, None)
                return agent_cli(daemon, session)(
                    "mail", *args, "--account", account, "--json"
                )

            def uses(self):
                return [
                    (u["secret"], u["verb"], u["outcome"])
                    for u in daemon.app.state.credentials.uses()
                ]

            fake = pepper

        return Box()

    return build


def test_an_account_with_a_mail_secret_goes_to_agentmail_not_google(mailboxes):
    box = mailboxes("google-jeff-read")
    assert box.run("pepper", "search").exit_code == 0
    assert box.fake.seen == ["am-key"]


def test_an_account_with_google_tokens_goes_to_gmail(mailboxes):
    box = mailboxes("google-jeff-read")
    result = box.run("jeff", "search")
    assert result.exit_code == 0, result.output
    assert unmarked([m["subject"] for m in json.loads(result.output)][0]) == "Hello"
    assert box.fake.seen == []


def test_read_verbs_use_the_read_secret_and_the_others_the_act_secret(mailboxes):
    box = mailboxes("google-jeff-read", "google-jeff-act")
    box.run("jeff", "search")
    box.run("jeff", "draft", "friend@example.com", "Lunch?", "Noon works.")
    assert box.uses()[-2:] == [
        ("google-jeff-read", "mail search", "ok"),
        ("google-jeff-act", "mail draft", "ok"),
    ]


@pytest.mark.parametrize(
    "verb", [["draft", "a@example.com", "s", "t"], ["send", "a@example.com", "s", "t"]]
)
def test_without_the_act_secret_a_write_is_refused_naming_the_next_step(
    mailboxes, verb
):
    box = mailboxes("google-jeff-read")
    result = box.run("jeff", *verb)
    assert result.exit_code == exitcodes.NOT_ALLOWED
    assert "ea secret set google-jeff-act" in result.output


def test_an_account_with_no_secret_at_all_is_refused_naming_the_agentmail_secret(
    mailboxes,
):
    result = mailboxes().run("nobody", "search")
    assert result.exit_code == exitcodes.NOT_ALLOWED
    assert "mail-nobody" in result.output
