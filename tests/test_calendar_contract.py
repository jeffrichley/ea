"""The calendar contract: what `ea calendar` does for any provider behind it.

One suite, run against the fake provider and the Google Calendar adapter alike (the
adapter on replayed HTTP recordings over the real httpx client). A provider that passes
this is a calendar provider: adding one means writing its adapter, its recordings, and
one line in `BACKENDS`. Every test drives the CLI and takes event ids from `list`.
"""

import json

import pytest

from ea import exitcodes
from ea.untrusted import CAP
from helpers import (
    CALENDAR_NARROW,
    CALENDAR_WINDOW,
    fake_calendar,
    gcal_calendar,
    unmarked,
)

BACKENDS = {"fake": fake_calendar, "gcal": gcal_calendar}
PEPPER_TOKEN = "the-pepper-token-7d1e"
LUNCH = (
    "create",
    "Lunch",
    "2026-12-10T12:00:00-05:00",
    "2026-12-10T13:00:00-05:00",
    "--attendee",
    "friend@example.com",
    "--description",
    "Noon works.",
)  # what the recording holds as the create's request
RESCHEDULE = (
    "--title",
    "Planning v2",
    "--start",
    "2026-12-09T11:00:00-05:00",
    "--end",
    "2026-12-09T12:00:00-05:00",
)  # what the recording holds as the update's request


@pytest.fixture(params=sorted(BACKENDS))
def calendar(request, calendar_box):
    """`calendar(scenario)`: a box over this backend in that state."""
    return lambda scenario="agenda": calendar_box(
        BACKENDS[request.param](scenario), PEPPER_TOKEN
    )


def events(box, *args, window=CALENDAR_WINDOW):
    result = box.run("list", *window, *args, "--json")
    assert result.exit_code == 0, result.output
    return json.loads(result.output)


def id_of(box, title):
    (found,) = [e for e in events(box) if unmarked(e["title"]) == title]
    return found["id"]


def show(box, title, *flags):
    result = box.run("show", id_of(box, title), "--json", *flags)
    assert result.exit_code == 0, result.output
    return json.loads(result.output)


def test_list_gives_the_window_earliest_first_and_no_description(calendar):
    found = events(calendar())
    assert [unmarked(e["title"]) for e in found] == ["Standup", "Planning", "Offsite"]
    for e in found:
        assert {"id", "title", "start", "end", "attendees", "response"} <= set(e)
        assert e["description"] is None


def test_list_shows_the_accounts_own_answer_to_an_invitation(calendar):
    (standup, *_) = events(calendar())
    assert standup["response"] == "needsAction"
    assert "pepper@example.com" in standup["attendees"]


def test_list_honours_the_window_and_the_limit(calendar):
    box = calendar()
    assert [unmarked(e["title"]) for e in events(box, window=CALENDAR_NARROW)] == [
        "Standup"
    ]
    assert len(events(box, "--limit", "2")) == 2


def test_a_description_is_stripped_of_html_and_marked_untrusted(calendar):
    description = show(calendar(), "Standup")["description"]
    assert description.startswith("<untrusted")
    assert "Agenda: roadmap" in description
    for debris in ("<b>", "steal()"):
        assert debris not in description


def test_list_adds_wrapped_descriptions_only_when_asked(calendar):
    found = events(calendar(), "--descriptions")
    assert all(e["description"].startswith("<untrusted") for e in found)


def test_a_long_description_is_capped_and_the_rest_read_from_its_offset(calendar):
    box = calendar()
    first = show(box, "Planning")
    assert first["next_offset"] is not None
    assert len(first["description"]) < CAP + 600
    rest = show(box, "Planning", "--offset", str(first["next_offset"]))
    assert rest["description"].count("word") > 0


def test_text_inside_a_description_cannot_close_its_marker(calendar):
    description = show(calendar(), "Offsite")["description"]
    assert description.count("</untrusted>") == 1
    assert description.rstrip().endswith("</untrusted>")


def test_creating_an_event_gives_back_an_id(calendar):
    result = calendar().run(*LUNCH, "--json")
    assert result.exit_code == 0, result.output
    assert json.loads(result.output)["id"]


def test_an_invitation_can_be_answered(calendar):
    box = calendar()
    result = box.run("respond", id_of(box, "Standup"), "accepted")
    assert result.exit_code == 0, result.output


def test_an_event_can_be_changed(calendar):
    box = calendar()
    result = box.run("update", id_of(box, "Planning"), *RESCHEDULE)
    assert result.exit_code == 0, result.output


def test_an_unknown_event_is_a_failure_not_a_crash(calendar):
    result = calendar("not_found").run("show", "missing")
    assert result.exit_code == exitcodes.FAILED


@pytest.mark.parametrize("scenario", ["auth_failure", "rate_limited", "unavailable"])
def test_a_provider_that_cannot_answer_is_a_failure_without_the_token(
    calendar, scenario
):
    result = calendar(scenario).run("list", *CALENDAR_WINDOW)
    assert result.exit_code == exitcodes.FAILED
    assert PEPPER_TOKEN not in result.output


def test_reads_use_the_read_token_and_changes_the_act_token(calendar):
    box = calendar()
    box.run("list", *CALENDAR_WINDOW)
    box.run(*LUNCH)
    secrets = [(u["verb"], u["secret"]) for u in box.uses() if u["outcome"] == "ok"]
    assert secrets == [
        ("calendar list", "google-pepper-read"),
        ("calendar create", "google-pepper-act"),
    ]


def test_an_agent_with_only_the_read_token_reads_but_cannot_change(calendar):
    box = calendar()
    read = box.run("list", *CALENDAR_WINDOW, agent="scout")
    refused = box.run(*LUNCH, agent="scout")
    assert read.exit_code == 0, read.output
    assert refused.exit_code == exitcodes.NOT_ALLOWED


def test_each_verb_is_logged_with_its_tag(calendar):
    box = calendar()
    box.run("list", *CALENDAR_WINDOW)
    box.run("show", id_of(box, "Standup"))
    box.run(*LUNCH)
    box.run("respond", id_of(box, "Standup"), "accepted")
    box.run("update", id_of(box, "Planning"), *RESCHEDULE)
    verbs = [
        (u["verb"], u["tag"], u["outcome"])
        for u in box.uses()
        if u["verb"] in {"calendar create", "calendar respond", "calendar update"}
        or u["verb"] == "calendar show"
    ]
    assert verbs == [
        ("calendar show", "read", "ok"),
        ("calendar create", "outbound", "ok"),
        ("calendar respond", "outbound", "ok"),
        ("calendar update", "change", "ok"),
    ]
