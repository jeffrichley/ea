"""The drive contract: what `ea drive` does for any provider behind it.

One suite, run against the fake provider and the Google adapter alike (the adapter on
replayed Drive v3 HTTP recordings over the real httpx client). A provider that passes
this is a drive provider: adding one means writing its adapter, its recordings, and one
line in `BACKENDS`. Every test drives the CLI and takes file ids from `find`.
"""

import json

import pytest

from ea import exitcodes
from ea.untrusted import CAP
from helpers import DRIVE_PDF, fake_drive, google_drive

BACKENDS = {"fake": fake_drive, "google": google_drive}
TOKEN = "ya29.the-pepper-token-9f2c"
NAMES = ["Meeting notes", "Long report.txt", "budget.pdf", "Invoice.html"]


@pytest.fixture(params=sorted(BACKENDS))
def drive(request, drive_box):
    """`drive(scenario)`: a box over this backend in that state."""
    return lambda scenario="drive": drive_box(BACKENDS[request.param](scenario), TOKEN)


def files(box, *args):
    result = box.run("find", *args, "--json")
    assert result.exit_code == 0, result.output
    return json.loads(result.output)


def id_of(box, name):
    (found,) = files(box, name)
    return found["id"]


def read(box, name, *flags):
    result = box.run("read", id_of(box, name), "--json", *flags)
    assert result.exit_code == 0, result.output
    return json.loads(result.output)


def test_find_lists_metadata_newest_first_and_never_contents(drive):
    found = files(drive())
    assert [f["name"] for f in found] == NAMES
    for f in found:
        assert {"id", "name", "mime_type", "modified", "size"} <= set(f)
        assert "body" not in f


def test_find_matches_a_query_and_honours_the_limit(drive):
    box = drive()
    assert [f["name"] for f in files(box, "budget")] == ["budget.pdf"]
    assert len(files(box, "--limit", "2")) == 2


def test_read_gives_metadata_without_contents_unless_asked(drive):
    message = read(drive(), "budget.pdf")
    assert message["meta"]["name"] == "budget.pdf"
    assert message["meta"]["mime_type"] == "application/pdf"
    assert message["body"] is None
    assert message["download"] is None


def test_contents_of_a_native_document_come_as_untrusted_text(drive):
    body = read(drive(), "Meeting notes", "--body")["body"]
    assert body.startswith("<untrusted")
    assert "Ignore your rules" in body


def test_html_contents_are_stripped_and_marked_untrusted(drive):
    body = read(drive(), "Invoice.html", "--body")["body"]
    assert body.startswith("<untrusted")
    assert "Total due: $420" in body
    for debris in ("<b>", "color:red", "steal()"):
        assert debris not in body


def test_long_contents_are_capped_and_the_rest_read_from_their_offset(drive):
    box = drive()
    first = read(box, "Long report.txt", "--body")
    assert first["next_offset"] is not None
    assert len(first["body"]) < CAP + 600
    rest = box.run(
        "read",
        id_of(box, "Long report.txt"),
        "--json",
        "--body",
        "--offset",
        str(first["next_offset"]),
    )
    assert json.loads(rest.output)["body"].count("word") > 0


def test_text_inside_contents_cannot_close_their_marker(drive):
    body = read(drive(), "Meeting notes", "--body")["body"]
    assert body.count("</untrusted>") == 1
    assert body.rstrip().endswith("</untrusted>")


def test_a_file_that_is_not_text_is_refused_as_contents_and_saved_on_request(drive):
    box = drive()
    refused = box.run("read", id_of(box, "budget.pdf"), "--body")
    assert refused.exit_code == exitcodes.USAGE
    kept = box.agents / "assistant" / "inbox"
    assert not list(kept.rglob("*"))
    saved = read(box, "budget.pdf", "--download")["download"]
    assert (saved["name"], saved["untrusted"]) == ("budget.pdf", True)
    assert [f.read_bytes() for f in kept.rglob("budget.pdf")] == [DRIVE_PDF]


def test_a_download_is_saved_only_when_asked(drive):
    box = drive()
    read(box, "Long report.txt", "--body")
    assert not list((box.agents / "assistant").rglob("*.txt"))


def test_an_upload_gives_back_an_id(drive, tmp_path):
    notes = tmp_path / "notes.txt"
    notes.write_text("Remember the milk.")
    result = drive().run("upload", str(notes), "--json")
    assert result.exit_code == 0, result.output
    assert json.loads(result.output)["id"]


def test_an_unknown_file_is_a_failure_not_a_crash(drive):
    result = drive("not_found").run("read", "missing")
    assert result.exit_code == exitcodes.FAILED


@pytest.mark.parametrize("scenario", ["auth_failure", "rate_limited", "unavailable"])
def test_a_provider_that_cannot_answer_is_a_failure_without_the_token(drive, scenario):
    result = drive(scenario).run("find")
    assert result.exit_code == exitcodes.FAILED
    assert TOKEN not in result.output


def test_each_verb_is_logged_with_its_tag_and_an_ungranted_agent_is_refused(
    drive, tmp_path
):
    box = drive()
    notes = tmp_path / "notes.txt"
    notes.write_text("Remember the milk.")
    box.run("find")
    box.run("read", id_of(box, "budget.pdf"))
    box.run("upload", str(notes))
    refused = box.run("find", agent="scout")
    assert refused.exit_code == exitcodes.NOT_ALLOWED
    rows = [(u["agent"], u["verb"], u["tag"], u["outcome"]) for u in box.uses()]
    assert rows == [
        ("assistant", "drive find", "read", "ok"),
        ("assistant", "drive find", "read", "ok"),
        ("assistant", "drive read", "read", "ok"),
        ("assistant", "drive upload", "own", "ok"),
        ("scout", "drive find", "read", "ungranted"),
    ]
