"""The mail contract: what `ea mail` does for any provider behind it.

One suite, run against the fake provider and the AgentMail and Gmail adapters alike (the
adapters on replayed HTTP recordings over the real httpx client). A provider that passes this is a
mail provider: adding one means writing its adapter, its recordings, and one line in
`BACKENDS`. Every test drives the CLI and takes message ids from `search`.
"""

import json

import pytest

from ea import exitcodes
from ea.untrusted import CAP
from helpers import agentmail_mailbox, fake_mailbox, gmail_mailbox, unmarked

BACKENDS = {
    "fake": fake_mailbox,
    "agentmail": agentmail_mailbox,
    "gmail": gmail_mailbox,
}
PEPPER_KEY = "the-pepper-key-9f2c"


@pytest.fixture(params=sorted(BACKENDS))
def mailbox(request, mail_box):
    """`mailbox(scenario)`: a box over this backend in that state."""
    return lambda scenario="inbox": mail_box(
        BACKENDS[request.param](scenario), PEPPER_KEY
    )


def messages(box, *args):
    result = box.run("search", *args, "--json")
    assert result.exit_code == 0, result.output
    return json.loads(result.output)


def id_of(box, subject):
    (found,) = messages(box, subject)
    return found["id"]


def read(box, subject, *flags):
    result = box.run("read", id_of(box, subject), "--json", *flags)
    assert result.exit_code == 0, result.output
    return json.loads(result.output)


def test_search_lists_metadata_newest_first_and_never_a_body(mailbox):
    found = messages(mailbox())
    assert [unmarked(m["subject"]) for m in found] == [
        "Hello",
        "Long news",
        "Invoice 42 due",
    ]
    for m in found:
        assert {"id", "sender", "subject", "date", "size"} <= set(m)
        assert "body" not in m


def test_search_matches_sender_or_subject_and_honours_the_limit(mailbox):
    box = mailbox()
    assert [unmarked(m["subject"]) for m in messages(box, "invoice")] == [
        "Invoice 42 due"
    ]
    assert [unmarked(m["subject"]) for m in messages(box, "news@example.com")] == [
        "Long news"
    ]
    assert len(messages(box, "--limit", "2")) == 2


def test_read_gives_metadata_without_a_body_unless_asked(mailbox):
    message = read(mailbox(), "Invoice 42")
    assert unmarked(message["meta"]["subject"]) == "Invoice 42 due"
    assert message["body"] is None


def test_a_body_is_stripped_of_html_and_marked_untrusted(mailbox):
    body = read(mailbox(), "Invoice 42", "--body")["body"]
    assert body.startswith("<untrusted")
    assert "Total due: $420" in body
    for debris in ("<b>", "color:red", "steal()"):
        assert debris not in body


def test_a_long_body_is_capped_and_the_rest_read_from_its_offset(mailbox):
    box = mailbox()
    first = read(box, "Long news", "--body")
    assert first["next_offset"] is not None
    assert len(first["body"]) < CAP + 600
    rest = box.run(
        "read",
        id_of(box, "Long news"),
        "--json",
        "--body",
        "--offset",
        str(first["next_offset"]),
    )
    assert json.loads(rest.output)["body"].count("word") > 0


def test_text_inside_a_body_cannot_close_its_marker(mailbox):
    body = read(mailbox(), "Hello", "--body")["body"]
    assert body.count("</untrusted>") == 1
    assert body.rstrip().endswith("</untrusted>")


def test_attachments_are_listed_and_saved_only_when_asked(mailbox):
    box = mailbox()
    listed = read(box, "Invoice 42")["attachments"]
    assert [(a["name"], a["untrusted"], a["path"]) for a in listed] == [
        ("invoice.pdf", True, None)
    ]
    saved = read(box, "Invoice 42", "--attachments")["attachments"][0]
    assert saved["name"] == "invoice.pdf"
    path = box.agents / "assistant" / "inbox"
    assert [f.read_bytes() for f in path.rglob("invoice.pdf")] == [b"%PDF-1.4 fake"]


@pytest.mark.parametrize("verb", ["draft", "send"])
def test_drafting_and_sending_give_back_an_id(mailbox, verb):
    result = mailbox().run(
        verb, "friend@example.com", "Lunch?", "Noon works.", "--json"
    )
    assert result.exit_code == 0, result.output
    assert json.loads(result.output)["id"]


def test_a_reply_gives_back_an_id(mailbox):
    box = mailbox()
    result = box.run("reply", id_of(box, "Invoice 42"), "Paid, thanks.", "--json")
    assert result.exit_code == 0, result.output
    assert json.loads(result.output)["id"]


def test_a_label_goes_on_a_message(mailbox):
    box = mailbox()
    result = box.run("label", id_of(box, "Invoice 42"), "handled")
    assert result.exit_code == 0, result.output


def test_an_unknown_message_is_a_failure_not_a_crash(mailbox):
    result = mailbox("not_found").run("read", "missing")
    assert result.exit_code == exitcodes.FAILED


@pytest.mark.parametrize("scenario", ["auth_failure", "rate_limited", "unavailable"])
def test_a_provider_that_cannot_answer_is_a_failure_without_the_key(mailbox, scenario):
    result = mailbox(scenario).run("search")
    assert result.exit_code == exitcodes.FAILED
    assert PEPPER_KEY not in result.output


def test_each_verb_is_logged_with_its_tag_and_an_ungranted_agent_is_refused(mailbox):
    box = mailbox()
    box.run("send", "friend@example.com", "Lunch?", "Noon works.")
    box.run("draft", "friend@example.com", "Lunch?", "Noon works.")
    refused = box.run("send", "x@example.com", "Hi", "Hi", agent="scout")
    assert refused.exit_code == exitcodes.NOT_ALLOWED
    rows = [(u["agent"], u["verb"], u["tag"], u["outcome"]) for u in box.uses()]
    assert rows == [
        ("assistant", "mail send", "outbound", "ok"),
        ("assistant", "mail draft", "own", "ok"),
        ("scout", "mail send", "outbound", "ungranted"),
    ]
