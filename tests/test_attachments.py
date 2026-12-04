"""Attachments: the daemon saves what the principal attaches and the agent gets it."""

import os
import time

import pytest

from ea.attachments import KEEP_DAYS, STAGED, AttachmentStore
from ea.launcher import FakeLauncher
from test_daemon import items_of, wait_for_item

PNG = b"\x89PNG\r\n\x1a\n-pretend-pixels"


@pytest.fixture
def thread_id(daemon):
    created = daemon.client.post("/threads", json={"text": "hello"})
    wait_for_item(daemon, created.json()["id"], "assistant")
    return created.json()["id"]


def upload(daemon, thread_id, name="photo.png", data=PNG, media_type="image/png"):
    return daemon.client.post(
        f"/threads/{thread_id}/attachments",
        params={"name": name},
        content=data,
        headers={"Content-Type": media_type},
    )


def send(daemon, thread_id, text, attachments):
    response = daemon.client.post(
        f"/threads/{thread_id}/messages",
        json={"text": text, "attachments": attachments},
    )
    assert response.status_code == 201
    return response.json()


def test_an_upload_is_saved_and_described(daemon, thread_id):
    response = upload(daemon, thread_id)

    assert response.status_code == 201
    saved = response.json()
    assert (saved["name"], saved["media_type"], saved["size_bytes"]) == (
        "photo.png",
        "image/png",
        len(PNG),
    )
    fetched = daemon.client.get(f"/threads/{thread_id}/attachments/{saved['id']}")
    assert fetched.content == PNG
    assert fetched.headers["content-type"] == "image/png"


def test_a_message_references_its_attachments_on_the_item(daemon, thread_id):
    saved = upload(daemon, thread_id).json()

    item = send(daemon, thread_id, "look at this", [saved["id"]])

    assert item["body"]["text"] == "look at this"
    assert item["body"]["attachments"] == [saved]
    assert any(
        i["body"].get("attachments") == [saved] for i in items_of(daemon, thread_id)
    )


def test_a_message_may_be_only_attachments(daemon, thread_id):
    saved = upload(daemon, thread_id).json()

    item = send(daemon, thread_id, "", [saved["id"]])

    assert item["gist"]
    assert item["body"]["attachments"] == [saved]


def test_a_message_with_neither_text_nor_attachments_is_refused(daemon, thread_id):
    response = daemon.client.post(
        f"/threads/{thread_id}/messages", json={"text": "  ", "attachments": []}
    )
    assert response.status_code == 422


def test_an_unknown_attachment_is_refused(daemon, thread_id):
    response = daemon.client.post(
        f"/threads/{thread_id}/messages",
        json={"text": "hi", "attachments": ["nope"]},
    )
    assert response.status_code == 422


def test_an_attachment_belongs_to_its_thread(daemon, thread_id):
    other = daemon.client.post("/threads", json={"text": "other"}).json()["id"]
    saved = upload(daemon, other).json()

    response = daemon.client.post(
        f"/threads/{thread_id}/messages",
        json={"text": "hi", "attachments": [saved["id"]]},
    )

    assert response.status_code == 422
    assert (
        daemon.client.get(f"/threads/{thread_id}/attachments/{saved['id']}").status_code
        == 404
    )


def test_an_upload_to_an_unknown_thread_is_refused(daemon):
    assert upload(daemon, "nope").status_code == 404


def test_an_empty_or_oversized_upload_is_refused(daemon, thread_id):
    assert upload(daemon, thread_id, data=b"").status_code == 422
    assert (
        upload(daemon, thread_id, data=b"x" * (20 * 1024 * 1024 + 1)).status_code == 413
    )


def test_an_image_over_the_api_limit_is_refused_up_front_naming_the_limit(
    daemon, thread_id
):
    five_mb = 5 * 1024 * 1024

    too_big = upload(daemon, thread_id, data=b"x" * (five_mb + 1))
    just_fits = upload(daemon, thread_id, data=b"x" * five_mb)

    assert too_big.status_code == 413
    assert "5 MB" in too_big.json()["detail"]
    assert just_fits.status_code == 201


def test_a_file_that_is_not_an_image_may_pass_the_image_limit(daemon, thread_id):
    notes = b"x" * (6 * 1024 * 1024)

    saved = upload(
        daemon, thread_id, name="notes.txt", data=notes, media_type="text/plain"
    )

    assert saved.status_code == 201


def test_a_name_cannot_climb_out_of_the_attachments_folder(daemon, thread_id):
    saved = upload(daemon, thread_id, name="../../evil.txt", media_type="text/plain")

    assert saved.status_code == 201
    assert saved.json()["name"] == "evil.txt"


def test_the_agent_is_given_the_attached_files_on_its_turn(make_daemon):
    daemon = make_daemon(FakeLauncher())
    created = daemon.client.post("/threads", json={"text": "hello"}).json()["id"]
    wait_for_item(daemon, created, "assistant")
    photo = upload(daemon, created).json()
    notes = upload(
        daemon, created, "notes.txt", b"remember", media_type="text/plain"
    ).json()

    first = send(daemon, created, "what is this?", [photo["id"], notes["id"]])
    wait_for_item(daemon, created, "assistant", after=first["seq"])

    request = daemon.launcher.started[-1]
    assert request.prompt == "what is this?"
    assert [(a.name, a.media_type) for a in request.attachments] == [
        ("photo.png", "image/png"),
        ("notes.txt", "text/plain"),
    ]
    assert [a.path.read_bytes() for a in request.attachments] == [PNG, b"remember"]


def stage(daemon, name="photo.png", data=PNG, media_type="image/png"):
    """Upload a file picked before its thread exists."""
    return daemon.client.post(
        "/attachments",
        params={"name": name},
        content=data,
        headers={"Content-Type": media_type},
    )


def test_a_new_thread_starts_with_files_picked_before_it_existed(make_daemon):
    daemon = make_daemon(FakeLauncher())
    photo = stage(daemon).json()

    created = daemon.client.post(
        "/threads", json={"text": "what is this?", "attachments": [photo["id"]]}
    )

    assert created.status_code == 201
    thread_id = created.json()["id"]
    [first] = items_of(daemon, thread_id)[:1]
    assert first["body"]["attachments"] == [photo]
    fetched = daemon.client.get(f"/threads/{thread_id}/attachments/{photo['id']}")
    assert fetched.content == PNG
    wait_for_item(daemon, thread_id, "assistant")
    [request] = daemon.launcher.started
    assert [a.name for a in request.attachments] == ["photo.png"]


def test_a_new_thread_may_start_with_only_files(daemon):
    notes = stage(daemon, "notes.txt", b"remember", "text/plain").json()

    created = daemon.client.post("/threads", json={"attachments": [notes["id"]]})

    assert created.status_code == 201
    assert created.json()["title"]


def test_a_staged_file_starts_one_thread_only(daemon):
    photo = stage(daemon).json()
    body = {"text": "one", "attachments": [photo["id"]]}

    first = daemon.client.post("/threads", json=body)
    second = daemon.client.post("/threads", json=body)

    assert (first.status_code, second.status_code) == (201, 422)


def test_a_new_thread_with_neither_text_nor_files_is_refused(daemon):
    assert daemon.client.post("/threads", json={"text": "  "}).status_code == 422


DAY = 24 * 60 * 60


def age(path, seconds):
    """Make the file at `path` look saved `seconds` ago."""
    then = time.time() - seconds
    os.utime(path, (then, then))


def test_a_staged_file_never_sent_is_swept_after_a_day(tmp_path):
    files = AttachmentStore(tmp_path)
    old = files.save(STAGED, "old.txt", "text/plain", b"x")
    new = files.save(STAGED, "new.txt", "text/plain", b"x")
    age(old.path, DAY + 60)

    files.sweep(time.time())

    assert files.find(STAGED, old.id) is None
    assert files.find(STAGED, new.id) is not None


def test_a_sent_file_is_kept_its_days_then_swept(tmp_path):
    files = AttachmentStore(tmp_path)
    old = files.save("t1", "old.txt", "text/plain", b"x")
    recent = files.save("t1", "recent.txt", "text/plain", b"x")
    age(old.path, KEEP_DAYS * DAY + 60)
    age(recent.path, 2 * DAY)

    files.sweep(time.time())

    assert files.find("t1", old.id) is None
    assert files.find("t1", recent.id) is not None


def test_a_staged_file_keeps_its_days_from_when_it_is_sent(tmp_path):
    files = AttachmentStore(tmp_path)
    staged = files.save(STAGED, "picked.txt", "text/plain", b"x")
    age(staged.path, DAY - 60)

    files.adopt("t1", staged.id)
    files.sweep(time.time() + 2 * DAY)

    assert files.find("t1", staged.id) is not None
