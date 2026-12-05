"""The `ea` skill in the home, the `precompact` hook, and the save prompt a worker
session gets before it closes."""

import json
import re

from ea.agent_cli import NOT_YET_IN_STORE
from ea.hooks import CATALOGUE, HOME_HOOKS
from ea.launcher import FakeLauncher, TextDelta
from ea.ledger import NewTask
from helpers import run_ea, wait_for

VERBS = (
    "ea add",
    "ea write",
    "--supersedes",
    "--new",
    "--due",
    "ea confirm",
    "ea end",
    "ea link",
    "ea unlink",
    "ea alias",
    "ea pin",
    "ea kind",
    "ea index",
    "ea about",
    "ea show",
    "ea find",
    "ea timeline",
    "--store",
    "ea forget",
)
HOOK_INPUT = json.dumps({"hook_event_name": "PreCompact", "trigger": "auto"})


def skill_text(files) -> str:
    return (
        files / "agents" / "assistant" / ".claude" / "skills" / "ea" / "SKILL.md"
    ).read_text()


def test_setup_puts_the_ea_skill_in_the_home(setup, files):
    setup()

    text = skill_text(files)

    assert re.match(r"---\nname: ea\ndescription: .+\n---\n", text)


def test_the_skill_names_every_memory_verb(setup, files):
    setup()

    text = skill_text(files)

    assert [verb for verb in VERBS if verb not in text] == []


def test_the_skill_says_to_retry_a_missed_find_with_rewordings(setup, files):
    setup()

    text = skill_text(files).lower()

    assert "reword" in text
    assert "2-3" in text


def test_setup_leaves_an_edited_skill_alone(setup, files):
    setup()
    path = files / "agents" / "assistant" / ".claude" / "skills" / "ea" / "SKILL.md"
    path.write_text("mine")

    setup()

    assert path.read_text() == "mine"


def test_the_precompact_hook_is_catalogued_and_in_the_home():
    spec = CATALOGUE["precompact"]

    assert spec.event == "PreCompact"
    assert "precompact" in HOME_HOOKS


def test_the_precompact_hook_tells_the_summary_to_list_what_is_not_in_the_store(cli):
    result = cli("hook", "precompact", input=HOOK_INPUT)

    assert result.exit_code == 0, result.output
    assert NOT_YET_IN_STORE in result.output  # the heading the summary ends with
    assert "ea write" in result.output
    assert "ea add" in result.output


def test_a_worker_session_is_prompted_to_save_before_it_closes(make_daemon):
    seen = {}

    def script(request):
        seen["prompt"] = request.prompt
        run_ea(request, "hook", "precompact", stdin=HOOK_INPUT)
        return [TextDelta("ok")]

    daemon = make_daemon(FakeLauncher(script))
    daemon.ledger.create(
        NewTask(
            name="research", assignee="researcher", requester="assistant", brief="b"
        )
    )
    wait_for(lambda: "prompt" in seen)

    assert "ea write" in seen["prompt"]
    assert "ea add" in seen["prompt"]
    assert seen["prompt"].index("ea write") < seen["prompt"].index("End only after")
