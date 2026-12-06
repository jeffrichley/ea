"""`ea calendar` beyond the contract: refusals, the feature switch, what the fake keeps."""

import json

import pytest

from ea import exitcodes
from ea.calendars import CalendarEvent, FakeCalendarProvider
from helpers import CALENDAR_WINDOW, fake_calendar, unmarked

START, END = "2026-12-10T12:00:00-05:00", "2026-12-10T13:00:00-05:00"


@pytest.fixture
def box(calendar_box):
    return calendar_box(fake_calendar("agenda"))


def listed(box, *args):
    return json.loads(box.run("list", *CALENDAR_WINDOW, *args, "--json").output)


def test_what_was_created_responded_to_and_changed_shows_in_the_next_list(box):
    standup = listed(box)[0]
    made = json.loads(
        box.run(
            "create", "Lunch", START, END, "--attendee", "a@example.com", "--json"
        ).output
    )["id"]
    box.run("respond", standup["id"], "declined")
    box.run("update", standup["id"], "--title", "Standup (moved)")
    after = {e["id"]: e for e in listed(box)}
    assert unmarked(after[made]["title"]) == "Lunch"
    assert after[made]["attendees"] == ["a@example.com"]
    assert after[standup["id"]]["response"] == "declined"
    assert unmarked(after[standup["id"]]["title"]) == "Standup (moved)"


def test_a_description_given_to_create_is_kept_unwrapped_in_the_provider(calendar_box):
    fake = FakeCalendarProvider()
    box = calendar_box(fake)
    box.run("create", "Lunch", START, END, "--description", "Noon works.")
    assert [e.description for e in fake.events] == ["Noon works."]


@pytest.mark.parametrize(
    "args",
    [
        ("list", "--from", "2026-12-07T00:00:00", "--to", "2026-12-14T00:00:00+00:00"),
        ("list", "--from", "next week"),
        ("create", "Lunch", "2026-12-10T12:00:00", END),
        ("respond", "e1", "maybe"),
        ("update", "e1"),
    ],
)
def test_a_malformed_call_is_a_usage_error_and_never_reaches_the_provider(
    calendar_box, args
):
    fake = FakeCalendarProvider()
    box = calendar_box(fake)
    assert box.run(*args).exit_code == exitcodes.USAGE
    assert fake.seen == []


def test_an_agent_without_a_grant_is_refused(box):
    result = box.run("list", *CALENDAR_WINDOW, agent="stranger")
    assert result.exit_code == exitcodes.NOT_ALLOWED


def test_calendar_verbs_are_refused_while_the_feature_is_off(box):
    box.daemon.app.state.features.turn_off("calendar")
    result = box.run("list", *CALENDAR_WINDOW)
    assert result.exit_code == exitcodes.NOT_ALLOWED
    assert box.uses() == []


def test_calendar_verbs_are_hidden_from_whoami_while_the_feature_is_off(box):
    assert any(v.startswith("calendar") for v in box.may())
    box.daemon.app.state.features.turn_off("calendar")
    assert not any(v.startswith("calendar") for v in box.may())


def test_a_list_with_no_window_looks_a_week_ahead_from_now(calendar_box):
    soon = CalendarEvent(
        "s", "Soon", "2026-01-03T09:00:00+00:00", "2026-01-03T10:00:00+00:00"
    )
    later = CalendarEvent(
        "l", "Later", "2026-01-20T09:00:00+00:00", "2026-01-20T10:00:00+00:00"
    )
    box = calendar_box(
        FakeCalendarProvider(events=[soon, later])
    )  # the test clock starts 2026-01-01
    found = json.loads(box.run("list", "--json").output)
    assert [unmarked(e["title"]) for e in found] == ["Soon"]
