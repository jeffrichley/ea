"""Features: off, pending and on, who may flip them, and what off hides, refuses and pauses."""

import json
import re
from importlib import resources

import pytest

from ea import cli, signals
from ea.commands import FEATURE_COMMANDS
from ea.mail import FakeMailProvider
from ea.routine_jobs import RunJob
from ea.routine_triggers import OnSignal
from ea.routines import NewRoutine
from ea.store import ACTIVE, PAUSED
from helpers import FakeKeyStore

MAIL_ROW = re.compile(r"^│ mail\s", re.MULTILINE)


@pytest.fixture
def box(make_daemon, agent_cli, tmp_path):
    (tmp_path / "agents" / "assistant").mkdir(parents=True)
    daemon = make_daemon(keys=FakeKeyStore(), mail=FakeMailProvider())

    class Box:
        def __init__(self):
            self.daemon = daemon
            self.features = daemon.app.state.features
            self.routines = daemon.app.state.routines
            self.principal = agent_cli(daemon)
            self.connected = True  # whether the (fake) mail connection verifies
            self.features.verifiers["mail"] = lambda: (
                None if self.connected else "connect a mailbox"
            )

        def agent(self):
            thread = daemon.store.create_thread("t", "assistant")
            return agent_cli(daemon, daemon.tokens.issue("assistant", thread.id))

        def states(self):
            out = self.principal("feature", "list", "--json").output
            return {f["name"]: f for f in json.loads(out)}

        def routine_on_mail(self):
            return self.routines.create(
                NewRoutine(
                    owner="assistant",
                    trigger=OnSignal(
                        on="mail.received", filter={"from": "ada@example.com"}
                    ),
                    job=RunJob(prompt="triage"),
                )
            )

    return Box()


def test_every_feature_starts_off(box):
    states = box.states()

    assert {n: f["state"] for n, f in states.items()} == {
        "mail": "off",
        "calendar": "off",
        "drive": "off",
        "offsite-backup": "off",
    }


def test_turning_on_a_feature_that_verifies_makes_it_on(box):
    assert box.principal("feature", "on", "mail").exit_code == 0

    assert box.states()["mail"]["state"] == "on"


def test_turning_on_a_feature_whose_connection_is_not_verified_leaves_it_pending(box):
    box.connected = False

    box.principal("feature", "on", "mail")

    mail = box.states()["mail"]
    assert mail["state"] == "pending"
    assert mail["missing"]


def test_a_connect_flow_moves_a_pending_feature_to_on(box):
    box.connected = False
    box.principal("feature", "on", "mail")

    box.connected = True
    box.features.connected("mail")

    assert box.states()["mail"]["state"] == "on"


def test_a_connect_flow_does_not_turn_on_a_feature_the_principal_left_off(box):
    box.features.connected("mail")

    assert box.states()["mail"]["state"] == "off"


def test_a_connect_that_still_fails_keeps_it_pending(box):
    box.connected = False
    box.principal("feature", "on", "mail")

    box.features.connected("mail")

    assert box.states()["mail"]["state"] == "pending"


def test_a_feature_that_breaks_stays_on(box):
    box.principal("feature", "on", "mail")

    box.connected = False
    box.features.connected("mail")
    box.features.sync_routines()

    assert box.states()["mail"]["state"] == "on"


def test_an_agent_cannot_turn_a_feature_on_or_off(box):
    on = box.agent()("feature", "on", "mail")
    box.principal("feature", "on", "mail")
    off = box.agent()("feature", "off", "mail")

    assert (on.exit_code, off.exit_code) == (3, 3)
    assert box.states()["mail"]["state"] == "on"


def test_the_daemon_refuses_an_agents_token_on_the_flip_routes(box):
    session = box.daemon.tokens.issue("assistant", None)

    response = box.daemon.client.post(
        "/features/mail/on", headers={"Authorization": f"Bearer {session.token}"}
    )

    assert response.status_code == 409
    assert box.states()["mail"]["state"] == "off"


def test_an_agent_can_list_the_features(box):
    result = box.agent()("feature", "list", "--json")

    assert result.exit_code == 0
    assert {f["name"] for f in json.loads(result.output)} >= {"mail", "calendar"}


def test_an_unknown_feature_is_a_usage_error(box):
    assert box.principal("feature", "on", "telepathy").exit_code == 2


def test_every_change_of_state_is_logged_and_raised_as_a_signal(box):
    box.principal("feature", "on", "mail")
    box.principal("feature", "off", "mail")

    log = json.loads(box.principal("feature", "log", "--json").output)
    raised = signals.Signals(box.daemon.store).list_all("feature.changed")

    assert [(f["feature"], f["state"], f["by"]) for f in log] == [
        ("mail", "on", "principal"),
        ("mail", "off", "principal"),
    ]
    assert [s.subject["state"] for s in raised] == ["on", "off"]


def test_turning_on_what_is_already_on_logs_nothing(box):
    box.principal("feature", "on", "mail")
    box.principal("feature", "on", "mail")

    assert len(box.features.flips()) == 1


def test_an_off_features_verbs_are_refused_with_exit_4(box):
    result = box.agent()("mail", "search", "--account", "pepper")

    assert result.exit_code == 4


def test_a_pending_features_verbs_are_refused_with_exit_4(box):
    box.connected = False
    box.principal("feature", "on", "mail")

    assert box.agent()("mail", "search", "--account", "pepper").exit_code == 4


def test_a_features_verbs_work_again_once_it_is_on(box):
    box.principal("secret", "set", "mail-pepper", "--for", "assistant", input="value\n")
    box.principal("feature", "on", "mail")
    box.principal("feature", "off", "mail")
    box.principal("feature", "on", "mail")

    assert box.agent()("mail", "search", "--account", "pepper").exit_code == 0


def test_off_leaves_the_verbs_out_of_whoami_and_help(box):
    box.principal("feature", "on", "mail")
    on_may = json.loads(box.agent()("whoami", "--json").output)["may"]
    on_help = box.agent()("--help").output
    box.principal("feature", "off", "mail")

    off_may = json.loads(box.agent()("whoami", "--json").output)["may"]
    off_help = box.agent()("--help").output

    assert "mail search" in on_may
    assert MAIL_ROW.search(on_help)
    assert "mail search" not in off_may
    assert not MAIL_ROW.search(off_help)
    assert "feature list" in off_may


def test_what_an_agent_reads_at_session_start_names_no_feature_verb():
    """Skills and CLAUDE.md files are static: they must not name verbs a feature owns.

    A verb of a feature that is off is left out of help and `ea whoami`; text written
    into a home would keep advertising it, so a feature's verbs stay out of it.
    """
    assert cli.app  # importing the CLI registers the commands, so the verbs are known
    templates = resources.files("ea") / "templates"
    texts = [
        item.read_text()
        for item in (
            templates / "CLAUDE.md",
            templates / "assistant" / "CLAUDE.md",
            templates / "skills" / "ea" / "SKILL.md",
            templates / "playbooks" / "memory-hygiene.md",
        )
    ]

    assert FEATURE_COMMANDS  # the verbs of mail, calendar and drive are known
    for verb in FEATURE_COMMANDS:
        assert not [t for t in texts if re.search(rf"\bea {verb}\b", t)]


def test_a_routine_needing_an_off_feature_pauses_and_resumes_when_it_is_on(box):
    box.principal("feature", "on", "mail")
    routine = box.routine_on_mail()

    box.principal("feature", "off", "mail")
    held = box.routines.require(routine.id)

    box.principal("feature", "on", "mail")
    resumed = box.routines.require(routine.id)

    assert (held.state, held.pause_reason) == (PAUSED, "needs mail")
    assert resumed.state == ACTIVE
    assert resumed.pause_reason is None
    assert resumed.trigger == routine.trigger  # nothing about it was lost


def test_a_routine_made_while_its_feature_is_off_starts_paused(box):
    routine = box.routine_on_mail()

    assert routine.state == PAUSED
    assert routine.pause_reason == "needs mail"


def test_a_routine_paused_by_hand_is_not_resumed_by_the_feature(box):
    box.principal("feature", "on", "mail")
    routine = box.routine_on_mail()
    box.routines.pause(routine, by="assistant")

    box.principal("feature", "off", "mail")
    box.principal("feature", "on", "mail")

    assert box.routines.require(routine.id).state == PAUSED


def test_a_routine_that_needs_no_feature_is_untouched_by_a_flip(box):
    other = box.routines.create(
        NewRoutine(
            owner="assistant",
            trigger=OnSignal(on="task.done"),
            job=RunJob(prompt="x"),
        )
    )

    box.principal("feature", "on", "mail")
    box.principal("feature", "off", "mail")

    assert box.routines.require(other.id).state == ACTIVE


def test_off_deletes_no_secret(box, tmp_path):
    (tmp_path / "agents" / "assistant").mkdir(exist_ok=True, parents=True)
    box.principal("secret", "set", "mail-pepper", "--for", "assistant", input="value\n")
    box.principal("feature", "on", "mail")

    box.principal("feature", "off", "mail")

    names = json.loads(box.principal("secret", "list", "--json").output)
    assert names == ["mail-pepper"]
