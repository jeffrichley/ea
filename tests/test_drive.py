"""`ea drive` beyond the contract: the feature switch, which token each verb uses, and
what happens to the files it saves. Behaviour every provider shares is in
`test_drive_contract.py`; the Google adapter's own requests are in `test_google_drive.py`.
"""

import json

import pytest

from ea import exitcodes
from ea.drive import DriveFile, DriveMeta, FakeDriveProvider

READ_TOKEN = "ya29.read-token-1"
ACT_TOKEN = "ya29.act-token-2"


def make_file(name, data=b"hello", mime="text/plain", fid="f1"):
    return DriveFile(
        DriveMeta(fid, name, mime, "2026-12-01T00:00:00Z", len(data)), name, mime, data
    )


@pytest.fixture
def box(drive_box):
    provider = FakeDriveProvider(files=[make_file("a.txt")])
    drive = drive_box(provider, READ_TOKEN, act_token=ACT_TOKEN)
    drive.provider = provider
    return drive


def test_drive_is_refused_with_exit_4_while_it_is_off_or_pending(box):
    box.principal("feature", "off", "drive")
    assert box.run("find").exit_code == exitcodes.NOT_ALLOWED
    box.features.verifiers["drive"] = lambda: "connect Google: `ea connect google`"
    box.principal("feature", "on", "drive")
    assert box.features.get("drive").state == "pending"
    assert box.run("find").exit_code == exitcodes.NOT_ALLOWED
    assert box.provider.seen == []


def test_off_leaves_the_verbs_out_of_whoami(box):
    on = json.loads(box.agent_cli()("whoami", "--json").output)["may"]
    box.principal("feature", "off", "drive")
    off = json.loads(box.agent_cli()("whoami", "--json").output)["may"]
    assert {"drive find", "drive read", "drive upload"} <= set(on)
    assert not [verb for verb in off if verb.startswith("drive ")]


def test_finding_and_reading_use_the_read_token_and_uploading_the_act_token(
    box, tmp_path
):
    notes = tmp_path / "n.txt"
    notes.write_text("x")
    box.run("find")
    box.run("read", "f1", "--body")
    box.run("upload", str(notes))
    assert [json.loads(c)["access_token"] for c in box.provider.seen] == [
        READ_TOKEN,
        READ_TOKEN,
        ACT_TOKEN,
    ]


def test_upload_sends_the_name_bytes_type_and_folder(box, tmp_path):
    notes = tmp_path / "notes.txt"
    notes.write_bytes(b"Remember the milk.")
    result = box.run("upload", str(notes), "--name", "milk.txt", "--folder", "dir9")
    assert result.exit_code == 0, result.output
    assert box.provider.uploads == [
        ("milk.txt", b"Remember the milk.", "text/plain", "dir9")
    ]


def test_upload_without_an_act_consent_is_refused_and_logged_missing(
    drive_box, tmp_path
):
    provider = FakeDriveProvider()
    box = drive_box(provider, act=False)
    notes = tmp_path / "n.txt"
    notes.write_text("x")
    result = box.run("upload", str(notes))
    assert result.exit_code == exitcodes.NOT_ALLOWED
    assert provider.uploads == []
    assert [(u["verb"], u["outcome"]) for u in box.uses()] == [
        ("drive upload", "missing")
    ]


def test_a_missing_or_oversized_upload_never_reaches_the_provider(box, tmp_path):
    big = tmp_path / "big.bin"
    big.write_bytes(b"0" * (5 * 1024 * 1024 + 1))
    assert box.run("upload", str(tmp_path / "nope.txt")).exit_code == exitcodes.FAILED
    assert box.run("upload", str(big)).exit_code == exitcodes.USAGE
    assert box.provider.uploads == []


def test_a_name_cannot_save_a_download_outside_the_task_folder(drive_box):
    provider = FakeDriveProvider(
        files=[make_file("../../evil.txt"), make_file("../../evil.txt", fid="f2")]
    )
    box = drive_box(provider)
    first = json.loads(box.run("read", "f1", "--download", "--json").output)
    again = json.loads(box.run("read", "f1", "--download", "--json").output)
    inbox = box.agents / "assistant" / "inbox"
    assert {first["download"]["path"], again["download"]["path"]} == {
        str(p) for p in inbox.rglob("*.txt")
    }
    assert len(list(inbox.rglob("*.txt"))) == 2  # no overwrite
    assert (
        not list(box.agents.glob("evil*"))
        and not (box.agents.parent / "evil.txt").exists()
    )
