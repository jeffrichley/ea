import json


def make_thread(daemon, holder="assistant"):
    return daemon.store.create_thread("a topic", holder)


def session_for(daemon, agent="assistant", holder="assistant"):
    thread = make_thread(daemon, holder)
    return daemon.tokens.issue(agent, thread.id), thread


def test_whoami_shows_agent_token_thread_and_what_it_may_do(daemon, agent_cli):
    session, thread = session_for(daemon)

    result = agent_cli(daemon, session)("whoami", "--json")

    assert result.exit_code == 0, result.output
    info = json.loads(result.output)
    assert info["agent"] == "assistant"
    assert info["token_id"] == session.token_id
    assert "session" not in info
    assert info["thread"] == thread.id
    assert {
        "post message",
        "post progress",
        "thread read",
        "ask approval|choice|secret|withdraw",
    } <= set(info["may"])


def test_a_call_without_a_token_exits_4(daemon, agent_cli):
    assert agent_cli(daemon)("whoami").exit_code == 4


def test_a_token_the_daemon_never_issued_exits_4(daemon, agent_cli):
    session, _ = session_for(daemon)
    forged = type(session)(**{**session.__dict__, "token": "forged"})

    assert agent_cli(daemon, forged)("whoami").exit_code == 4


def test_a_revoked_token_exits_4(daemon, agent_cli):
    session, _ = session_for(daemon)
    daemon.tokens.revoke(session.token)

    assert agent_cli(daemon, session)("whoami").exit_code == 4


def test_with_no_daemon_running_an_agent_command_exits_1(cli, monkeypatch):
    monkeypatch.setenv("EA_TOKEN", "x")

    assert cli("whoami").exit_code == 1
