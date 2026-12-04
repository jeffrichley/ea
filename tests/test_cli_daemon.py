import json

import httpx
import pytest
import sqlalchemy as sa

from ea.store import migrate
from helpers import free_port, sse_events

pytestmark = pytest.mark.usefixtures("set_up")


def status(cli):
    result = cli("status", "--json")
    return result, json.loads(result.output) if result.output.strip() else None


def test_start_status_stop_cycle(cli):
    port = free_port()

    started = cli("start", "--port", str(port), "--launcher", "fake")
    result, info = status(cli)
    stopped = cli("stop")
    after, after_info = status(cli)

    assert started.exit_code == 0, started.output
    assert result.exit_code == 0
    assert info["running"] is True
    assert info["pid"] > 0
    assert info["url"] == f"http://127.0.0.1:{port}/"
    assert stopped.exit_code == 0
    assert after.exit_code == 3
    assert after_info["running"] is False


def test_status_names_pid_and_url_in_plain_output(cli):
    port = free_port()
    cli("start", "--port", str(port), "--launcher", "fake")

    result = cli("status")

    assert f"http://127.0.0.1:{port}/" in result.output
    assert "pid" in result.output


def test_start_twice_leaves_one_daemon(cli):
    port = free_port()
    cli("start", "--port", str(port), "--launcher", "fake")
    first = status(cli)[1]["pid"]

    again = cli("start", "--port", str(port), "--launcher", "fake")

    assert again.exit_code == 0
    assert status(cli)[1]["pid"] == first


def test_stop_when_nothing_runs_is_fine(cli):
    assert cli("stop").exit_code == 0


def test_the_started_daemon_answers_a_chat_end_to_end(cli):
    port = free_port()
    assert cli("start", "--port", str(port), "--launcher", "fake").exit_code == 0

    with httpx.Client(base_url=f"http://127.0.0.1:{port}", timeout=10) as client:
        thread_id = client.post("/threads", json={"text": "ping"}).json()["id"]
        with client.stream("GET", f"/threads/{thread_id}/stream") as response:
            for event, _id, data in sse_events(response.iter_lines()):
                if event == "item" and data["author"] == "assistant":
                    assert data["body"]["text"] == "You said: ping"
                    break


def test_the_daemon_migrates_a_fresh_store_on_start(cli, ea_home):
    assert not (ea_home / "ea.db").exists()

    cli("start", "--port", str(free_port()), "--launcher", "fake")

    assert (ea_home / "ea.db").exists()
    assert cli("status").exit_code == 0


@pytest.mark.parametrize("stale", ["empty-file", "old-revision"])
def test_the_cli_refuses_a_store_that_does_not_match_and_names_ea_start(
    cli, ea_home, stale
):
    ea_home.mkdir(parents=True)
    db = ea_home / "ea.db"
    if stale == "empty-file":
        sa.create_engine(f"sqlite:///{db}").connect().close()
    else:
        migrate(db)
        with sa.create_engine(f"sqlite:///{db}").begin() as conn:
            conn.execute(sa.text("UPDATE alembic_version SET version_num = 'ffff'"))

    result = cli("status")

    assert result.exit_code == 4
    assert "ea start" in result.output


def test_start_without_setup_refuses_naming_ea_setup(cli, tmp_path, monkeypatch):
    monkeypatch.setenv("EA_DIR", str(tmp_path / "no-homes-here"))

    result = cli("start", "--port", str(free_port()), "--launcher", "fake")

    assert result.exit_code == 5
    assert "ea setup" in result.output
    assert status(cli)[0].exit_code == 3  # and nothing was started
