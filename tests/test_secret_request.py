"""Secret requests: an agent asks for a credential, the principal supplies or declines.

They run through `ea ask secret` as an agent session and the daemon's answer route as
the principal, on `FakeLauncher`. A request is an item in a thread over a task on the
ledger assigned to the principal; the value goes only to the vault.
"""

import json
import sqlite3

import pytest

from ea.credentials import Credentials
from ea.launcher import FakeLauncher, TextDelta
from helpers import make_session, run_ea, wait_for

VALUE = "agentmail-key-VALUE-77d1"
ASK = (
    "ask",
    "secret",
    "agentmail-api-key",
    "--why",
    "Pepper's mailbox needs it",
    "--unlocks",
    "Pepper's own mailbox",
)


@pytest.fixture
def box(make_daemon, agent_cli, tmp_path):
    (tmp_path / "agents" / "assistant").mkdir(parents=True)
    return make_daemon()


def credentials(daemon) -> Credentials:
    return daemon.app.state.credentials


def file_secret(daemon, agent_cli, extra=()):
    session, thread = make_session(daemon)
    result = agent_cli(daemon, session)(*ASK, *extra)
    assert result.exit_code == 0, result.output
    [item] = [
        i for i in daemon.store.list_items(thread.id) if i.type == "secret_request"
    ]
    return session, thread, item


def answer(daemon, thread, item, **body):
    return daemon.client.post(f"/threads/{thread.id}/items/{item.id}/answer", json=body)


def current(daemon, thread, item):
    return next(i for i in daemon.store.list_items(thread.id) if i.id == item.id)


def test_asking_files_an_item_and_a_principal_task_and_ends_the_turn(box, agent_cli):
    session, thread = make_session(box)

    result = agent_cli(box, session)(*ASK, "--help-url", "https://x.test/keys", "--act")

    assert result.exit_code == 0, result.output
    assert "end your turn" in result.output
    [item] = [i for i in box.store.list_items(thread.id) if i.type == "secret_request"]
    assert item.body["name"] == "agentmail-api-key"
    assert item.body["unlocks"] == "Pepper's own mailbox"
    assert item.body["help_url"] == "https://x.test/keys"
    assert item.body["act"] is True
    assert item.body["state"] == "open"
    assert item.body["answer"] is None
    [task] = box.ledger.tasks(assignee="principal")
    assert task.kind == "secret"
    assert task.requester == "assistant"
    assert item.body["task_id"] == task.id


def test_asking_without_why_or_unlocks_is_a_usage_error(box, agent_cli):
    session, _ = make_session(box)
    run = agent_cli(box, session)

    assert run("ask", "secret", "k", "--unlocks", "x").exit_code == 2
    assert run("ask", "secret", "k", "--why", "x").exit_code == 2


def test_a_name_that_is_not_a_vault_name_is_a_usage_error(box, agent_cli):
    session, _ = make_session(box)

    result = agent_cli(box, session)(
        "ask", "secret", "Not A Name", "--why", "w", "--unlocks", "u"
    )

    assert result.exit_code == 2


def test_a_help_link_that_is_not_a_web_link_is_a_usage_error(box, agent_cli):
    session, _ = make_session(box)

    result = agent_cli(box, session)(*ASK, "--help-url", "javascript:alert(1)")

    assert result.exit_code == 2


def test_the_agent_cannot_file_it_through_the_generic_task_commands(box, agent_cli):
    session, _ = make_session(box)

    result = agent_cli(box, session)(
        "task", "create", "Secret: x", "--assignee", "principal", "--kind", "secret"
    )

    assert result.exit_code == 4


def test_a_secret_already_granted_is_refused_naming_the_next_command(box, agent_cli):
    credentials(box).set_secret("agentmail-api-key", VALUE, ["assistant"])
    session, _ = make_session(box)

    result = agent_cli(box, session)(*ASK)

    assert result.exit_code == 3
    assert "ea secret list" in result.output


def test_a_secret_in_the_vault_but_not_granted_can_still_be_asked_for(box, agent_cli):
    credentials(box).set_secret("agentmail-api-key", VALUE, [])

    file_secret(box, agent_cli)


def test_asking_twice_for_the_same_secret_is_refused_naming_withdraw(box, agent_cli):
    session, _, _ = file_secret(box, agent_cli)

    result = agent_cli(box, session)(*ASK)

    assert result.exit_code == 3
    assert "ea ask withdraw" in result.output


def test_two_agents_can_each_ask_for_the_same_name(box, agent_cli, tmp_path):
    (tmp_path / "agents" / "scout").mkdir()
    file_secret(box, agent_cli)
    session, _ = make_session(box, agent="scout")

    assert agent_cli(box, session)(*ASK).exit_code == 0


def test_supplying_stores_the_value_grants_the_agent_and_records_only_how(
    box, agent_cli
):
    _, thread, item = file_secret(box, agent_cli)

    response = answer(box, thread, item, value=VALUE)

    assert response.status_code == 200
    saved = current(box, thread, item)
    assert saved.body["state"] == "answered"
    assert saved.body["answer"]["how"] == "supplied"
    assert saved.body["answer"]["by"] == "principal"
    assert credentials(box).grants() == {"agentmail-api-key": ["assistant"]}
    assert box.ledger.tasks(assignee="principal")[0].status == "done"


def test_supplying_can_also_grant_other_agents(box, agent_cli, tmp_path):
    (tmp_path / "agents" / "scout").mkdir()
    _, thread, item = file_secret(box, agent_cli)

    response = answer(box, thread, item, value=VALUE, also_grant=["scout"])

    assert response.status_code == 200
    assert credentials(box).grants() == {"agentmail-api-key": ["assistant", "scout"]}
    assert current(box, thread, item).body["answer"]["how"] == "supplied"


def test_linking_grants_the_asker_an_existing_secret_and_records_linked(box, agent_cli):
    credentials(box).set_secret("shared-mail-key", VALUE, ["scout"])
    _, thread, item = file_secret(box, agent_cli)

    response = answer(box, thread, item, link="shared-mail-key")

    assert response.status_code == 200
    saved = current(box, thread, item)
    assert saved.body["state"] == "answered"
    assert saved.body["answer"]["how"] == "linked"
    assert saved.body["answer"]["linked"] == "shared-mail-key"
    assert credentials(box).grants() == {"shared-mail-key": ["assistant", "scout"]}
    assert box.ledger.tasks(assignee="principal")[0].status == "done"
    wait_for(lambda: box.launcher.started)
    [request] = box.launcher.started
    assert "shared-mail-key" in request.prompt
    assert "agentmail-api-key" in request.prompt
    assert VALUE not in request.prompt


def test_linking_can_also_grant_other_agents(box, agent_cli, tmp_path):
    (tmp_path / "agents" / "scout").mkdir()
    credentials(box).set_secret("shared-mail-key", VALUE, [])
    _, thread, item = file_secret(box, agent_cli)

    answer(box, thread, item, link="shared-mail-key", also_grant=["scout"])

    assert credentials(box).grants() == {"shared-mail-key": ["assistant", "scout"]}


@pytest.mark.parametrize(
    "body",
    [
        {"link": "no-such-secret"},
        {"link": "shared-mail-key", "value": VALUE},
        {"link": "shared-mail-key", "decision": "declined"},
        {"decision": "declined", "also_grant": ["assistant"]},
        {"value": VALUE, "also_grant": ["nobody"]},
        {"link": "shared-mail-key", "also_grant": ["nobody"]},
    ],
)
def test_a_link_or_widening_must_fit_the_request(box, agent_cli, body):
    credentials(box).set_secret("shared-mail-key", "other-VALUE", [])
    _, thread, item = file_secret(box, agent_cli)

    assert answer(box, thread, item, **body).status_code == 422
    assert current(box, thread, item).body["state"] == "open"
    assert credentials(box).grants() == {"shared-mail-key": []}


def test_an_agent_token_cannot_link_or_widen(box, agent_cli):
    credentials(box).set_secret("shared-mail-key", VALUE, [])
    session, thread, item = file_secret(box, agent_cli)

    for body in (
        {"link": "shared-mail-key"},
        {"decision": "declined", "also_grant": ["assistant"]},
    ):
        response = box.client.post(
            f"/threads/{thread.id}/items/{item.id}/answer",
            json=body,
            headers={"Authorization": f"Bearer {session.token}"},
        )
        assert response.status_code == 403
    assert credentials(box).grants() == {"shared-mail-key": []}


def test_the_value_reaches_a_verb_through_the_grant(box, agent_cli):
    _, thread, item = file_secret(box, agent_cli)
    answer(box, thread, item, value=VALUE)
    seen = []

    credentials(box).use(
        "assistant", "agentmail-api-key", "mail search", lambda v: seen.append(v)
    )

    assert seen == [VALUE]


def test_supplying_starts_a_new_worker_session_told_the_secret_is_ready(box, agent_cli):
    _, thread, item = file_secret(box, agent_cli)

    answer(box, thread, item, value=VALUE)

    wait_for(lambda: box.launcher.started)
    [request] = box.launcher.started
    assert request.agent == "assistant"
    assert "secret ready" in request.prompt.lower()
    assert "agentmail-api-key" in request.prompt
    assert VALUE not in request.prompt


def test_declining_closes_the_request_and_tells_a_new_worker_it_was_declined(
    box, agent_cli
):
    _, thread, item = file_secret(box, agent_cli)

    response = answer(box, thread, item, decision="declined")

    assert response.status_code == 200
    saved = current(box, thread, item)
    assert saved.body["answer"]["how"] == "declined"
    assert box.ledger.tasks(assignee="principal")[0].status == "done"
    assert credentials(box).names() == []
    wait_for(lambda: box.launcher.started)
    [request] = box.launcher.started
    assert "declined" in request.prompt.lower()
    assert "secret ready" not in request.prompt.lower()


def test_an_answered_request_cannot_be_answered_again(box, agent_cli):
    _, thread, item = file_secret(box, agent_cli)
    answer(box, thread, item, decision="declined")

    assert answer(box, thread, item, value=VALUE).status_code == 409
    assert credentials(box).names() == []


@pytest.mark.parametrize(
    "body",
    [
        {"decision": "approved"},
        {"value": VALUE, "decision": "declined"},
        {"value": ""},
        {"value": "   "},
        {"option_id": "1"},
        {"something_else": "no"},
    ],
)
def test_an_answer_must_fit_a_secret_request(box, agent_cli, body):
    _, thread, item = file_secret(box, agent_cli)

    assert answer(box, thread, item, **body).status_code == 422
    assert current(box, thread, item).body["state"] == "open"
    assert credentials(box).names() == []


def test_an_agent_token_cannot_supply_the_value(box, agent_cli):
    session, thread, item = file_secret(box, agent_cli)

    response = box.client.post(
        f"/threads/{thread.id}/items/{item.id}/answer",
        json={"value": VALUE},
        headers={"Authorization": f"Bearer {session.token}"},
    )

    assert response.status_code == 403
    assert credentials(box).names() == []


def test_the_requester_can_withdraw_an_open_request(box, agent_cli):
    session, thread, item = file_secret(box, agent_cli)

    result = agent_cli(box, session)("ask", "withdraw", "Secret: agentmail-api-key")

    assert result.exit_code == 0, result.output
    assert current(box, thread, item).body["state"] == "withdrawn"
    assert answer(box, thread, item, value=VALUE).status_code == 409


def test_a_request_from_a_session_with_no_thread_is_answered_by_its_task(
    box, agent_cli
):
    session = box.tokens.issue("assistant", None)
    assert agent_cli(box, session)(*ASK).exit_code == 0
    [task] = box.ledger.tasks(assignee="principal")

    response = box.client.post(f"/tasks/{task.id}/answer", json={"value": VALUE})

    assert response.status_code == 200
    assert response.json()["body"]["answer"]["how"] == "supplied"
    assert credentials(box).grants() == {"agentmail-api-key": ["assistant"]}


def test_a_request_is_a_needs_you_ask_on_home_and_pushes_a_phone(box, agent_cli):
    _, thread, item = file_secret(box, agent_cli)

    asks = box.client.get("/brief").json()["asks"]

    assert [a["type"] for a in asks] == ["secret_request"]
    assert asks[0]["id"] == item.id
    assert box.ledger.tasks(assignee="principal")[0].kind == "secret"


def test_the_value_appears_nowhere_ea_records(box, agent_cli):
    _, thread, item = file_secret(box, agent_cli)
    answer(box, thread, item, value=VALUE)
    wait_for(lambda: box.launcher.started)
    box.settled()
    uses = json.dumps(credentials(box).uses())
    box.store.engine.dispose()  # flush the WAL into the file

    db = sqlite3.connect(box.store.engine.url.database)
    dump = "\n".join(db.iterdump())
    db.close()
    thread_log = json.dumps(
        [
            box.client.get(f"/threads/{t['id']}/items").json()
            for t in box.client.get("/threads").json()
        ]
    )
    prompts = "\n".join(r.prompt for r in box.launcher.started)

    assert not [
        where
        for where, text in {
            "daemon store": dump,
            "push": repr(box.pushed()),
            "thread log": thread_log,
            "usage log": uses,
            "prompt": prompts,
            "brief": json.dumps(box.client.get("/brief").json()),
        }.items()
        if VALUE in text
    ]


def test_a_fake_session_asks_and_a_new_session_is_told_it_is_ready(
    make_daemon, tmp_path
):
    (tmp_path / "agents" / "assistant").mkdir(parents=True)

    def script(request):
        if "secret ready" in request.prompt.lower():
            run_ea(
                request,
                "task",
                "done",
                "Carry on: Secret: agentmail-api-key",
                "--gist",
                "Mailbox connected",
            )
            return [TextDelta("using it")]
        run_ea(request, *ASK)
        return [TextDelta("asked")]

    daemon = make_daemon(FakeLauncher(script))
    thread = daemon.client.post("/threads", json={"text": "set up mail"}).json()
    [item] = wait_for(
        lambda: [
            i
            for i in daemon.store.list_items(thread["id"])
            if i.type == "secret_request"
        ]
    )

    daemon.client.post(
        f"/threads/{thread['id']}/items/{item.id}/answer", json={"value": VALUE}
    )

    wait_for(
        lambda: any("secret ready" in r.prompt.lower() for r in daemon.launcher.started)
    )
    wait_for(
        lambda: any(
            t.name.startswith("Carry on") and t.status == "done"
            for t in daemon.ledger.tasks()
        )
    )


# --- connecting Google answers the request -------------------------------------------


GOOGLE_ASK = (
    "ask",
    "secret",
    "google-me-read",
    "--why",
    "I want to read your mail",
    "--unlocks",
    "reading your Gmail",
)


def file_google(daemon, agent_cli):
    session, thread = make_session(daemon)
    assert agent_cli(daemon, session)(*GOOGLE_ASK).exit_code == 0
    [item] = [
        i for i in daemon.store.list_items(thread.id) if i.type == "secret_request"
    ]
    return session, thread, item


def test_a_google_token_name_files_a_connect_method(box, agent_cli):
    _, _, item = file_google(box, agent_cli)

    assert item.body["method"] == {
        "kind": "connect",
        "provider": "Google",
        "account": "me",
        "access": "read",
    }


def test_connected_is_refused_until_the_token_is_granted_to_the_asker(box, agent_cli):
    _, thread, item = file_google(box, agent_cli)

    refused = answer(box, thread, item, decision="connected")

    assert refused.status_code == 409
    assert current(box, thread, item).body["state"] == "open"


def test_connected_answers_once_the_token_is_in_the_vault_for_the_asker(box, agent_cli):
    _, thread, item = file_google(box, agent_cli)
    credentials(box).set_secret("google-me-read", "{}", ["assistant"])

    saved = answer(box, thread, item, decision="connected")

    assert saved.status_code == 200, saved.text
    assert current(box, thread, item).body["answer"]["how"] == "connected"


def test_an_agent_cannot_answer_connected(box, agent_cli):
    session, thread, item = file_google(box, agent_cli)
    credentials(box).set_secret("google-me-read", "{}", ["assistant"])

    refused = box.client.post(
        f"/threads/{thread.id}/items/{item.id}/answer",
        json={"decision": "connected"},
        headers={"Authorization": f"Bearer {session.token}"},
    )

    assert refused.status_code == 403


def test_connected_and_a_pasted_value_each_fit_only_their_own_method(box, agent_cli):
    _, thread, google = file_google(box, agent_cli)
    _, pthread, paste = file_secret(box, agent_cli)

    assert answer(box, thread, google, value="pasted").status_code == 422
    assert answer(box, pthread, paste, decision="connected").status_code == 422
