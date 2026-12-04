"""What is the SDK launcher's own, beyond the contract: how it asks `claude` to run."""

import base64
import json
import re
from pathlib import Path

import pytest

from conftest import CASSETTES
from ea.attachments import KEEP_DAYS
from ea.home import EaHome
from ea.launcher import Attachment, Caps, RateLimit, Result, StartRequest, TextDelta
from ea.sdk_launcher import SdkLauncher
from helpers import collect, request_to

pytestmark = pytest.mark.anyio


def argv_of(replay):
    return replay.calls()[0]["argv"]


def option(argv, name):
    """The value of `--name value` or `--name=value` in an argv."""
    for index, arg in enumerate(argv):
        if arg == f"--{name}":
            return argv[index + 1]
        if arg.startswith(f"--{name}="):
            return arg.split("=", 1)[1]
    return None


async def test_the_result_carries_usage_and_cost(replay, monkeypatch, tmp_path):
    replay.play(monkeypatch, "reply")
    events = await collect(SdkLauncher(cli_path=replay.cli_path), request_to(tmp_path))
    result = events[-1]
    assert result.usage.input_tokens > 0
    assert result.usage.output_tokens > 0
    assert result.cost_usd > 0


async def test_a_rate_limit_event_carries_when_the_limit_resets(
    replay, monkeypatch, tmp_path
):
    replay.play(monkeypatch, "rate_limit")
    events = await collect(SdkLauncher(cli_path=replay.cli_path), request_to(tmp_path))
    (limit,) = [e for e in events if isinstance(e, RateLimit)]
    assert limit.resets_at.startswith("2026-")
    assert limit.window == "seven_day"


async def test_a_reply_with_no_streamed_deltas_is_taken_from_the_whole_message(
    replay, monkeypatch, tmp_path
):
    lines = [
        line
        for line in (CASSETTES / "reply.jsonl").read_text().splitlines()
        if json.loads(line)["type"] != "stream_event"
    ]
    cassette = tmp_path / "whole.jsonl"
    cassette.write_text("\n".join(lines) + "\n")
    monkeypatch.setenv("EA_CASSETTE", str(cassette))
    events = await collect(SdkLauncher(cli_path=replay.cli_path), request_to(tmp_path))
    assert [e.text for e in events if isinstance(e, TextDelta)] == ["pong"]


async def test_claude_dying_without_a_result_still_ends_in_an_error_result(
    replay, monkeypatch, tmp_path
):
    cassette = tmp_path / "dies.jsonl"
    cassette.write_text(json.dumps({"replay": "exit", "code": 1}) + "\n")
    monkeypatch.setenv("EA_CASSETTE", str(cassette))
    events = await collect(SdkLauncher(cli_path=replay.cli_path), request_to(tmp_path))
    assert isinstance(events[-1], Result)
    assert events[-1].is_error


async def test_a_missing_home_ends_in_an_error_and_is_not_created(
    replay, monkeypatch, tmp_path
):
    replay.play(monkeypatch, "reply")
    request = StartRequest(agent="assistant", home=tmp_path / "home", prompt="hi")
    events = await collect(SdkLauncher(cli_path=replay.cli_path), request)
    assert events[-1].is_error
    assert not request.home.exists()
    assert replay.calls() == []


async def test_a_turn_resumes_the_session_id_it_is_given(replay, monkeypatch, tmp_path):
    replay.play(monkeypatch, "reply")
    request = request_to(tmp_path, resume_id="abc-123")
    await collect(SdkLauncher(cli_path=replay.cli_path), request)
    assert option(argv_of(replay), "resume") == "abc-123"


async def test_no_prompt_waits_for_a_hand_to_accept_it(replay, monkeypatch, tmp_path):
    replay.play(monkeypatch, "reply")
    await collect(SdkLauncher(cli_path=replay.cli_path), request_to(tmp_path))
    assert option(argv_of(replay), "permission-mode") == "bypassPermissions"


async def test_the_turn_cap_is_passed_to_claude(replay, monkeypatch, tmp_path):
    replay.play(monkeypatch, "reply")
    request = request_to(tmp_path, caps=Caps(max_turns=7))
    await collect(SdkLauncher(cli_path=replay.cli_path), request)
    assert option(argv_of(replay), "max-turns") == "7"


async def test_the_agents_model_setting_picks_its_model(replay, monkeypatch, tmp_path):
    replay.play(monkeypatch, "reply")
    launcher = SdkLauncher(models={"assistant": "sonnet"}, cli_path=replay.cli_path)
    await collect(launcher, request_to(tmp_path))
    assert option(argv_of(replay), "model") == "sonnet"


async def test_a_jobs_model_overrides_the_agents_setting(replay, monkeypatch, tmp_path):
    replay.play(monkeypatch, "reply")
    launcher = SdkLauncher(models={"assistant": "sonnet"}, cli_path=replay.cli_path)
    await collect(launcher, request_to(tmp_path, model="haiku"))
    assert option(argv_of(replay), "model") == "haiku"


async def test_an_agent_with_no_setting_runs_on_claudes_default(
    replay, monkeypatch, tmp_path
):
    replay.play(monkeypatch, "reply")
    launcher = SdkLauncher(models={"other": "sonnet"}, cli_path=replay.cli_path)
    await collect(launcher, request_to(tmp_path))
    assert option(argv_of(replay), "model") is None


async def test_compacting_runs_the_compact_command_on_the_session(
    replay, monkeypatch, tmp_path
):
    replay.play(monkeypatch, "reply")
    launcher = SdkLauncher(cli_path=replay.cli_path)
    events = await collect(launcher, request_to(tmp_path))
    await launcher.compact(events[-1].session_id)
    calls = replay.calls()
    assert calls[-1] == {"prompt": "/compact"}
    assert option(calls[-2]["argv"], "resume") == events[-1].session_id


async def test_stopping_or_compacting_an_unknown_session_does_nothing(replay):
    launcher = SdkLauncher(cli_path=replay.cli_path)
    await launcher.stop("nobody")
    await launcher.compact("nobody")
    assert replay.calls() == []


async def test_the_requests_env_reaches_the_claude_process(
    replay, monkeypatch, tmp_path
):
    replay.play(monkeypatch, "reply")
    request = request_to(tmp_path, env={"EA_TOKEN": "tok", "EA_URL": "http://x"})
    await collect(SdkLauncher(cli_path=replay.cli_path), request)
    assert replay.calls()[0]["env"] == {"EA_TOKEN": "tok", "EA_URL": "http://x"}


def test_models_come_from_the_installs_settings_file(tmp_path):
    home = EaHome(tmp_path)
    assert home.models() == {}
    home.settings_file.write_text(json.dumps({"models": {"assistant": "opus"}}))
    assert home.models() == {"assistant": "opus"}


def test_nothing_outside_the_launcher_imports_the_agent_sdk():
    src = Path(__file__).parent.parent / "src" / "ea"
    importers = [
        path.name
        for path in src.rglob("*.py")
        if re.search(r"^\s*(import|from)\s+claude_agent_sdk", path.read_text(), re.M)
    ]
    assert importers == ["sdk_launcher.py"]


def attached(tmp_path, name, media_type, data):
    path = tmp_path / name
    path.write_bytes(data)
    return Attachment(name, media_type, path)


def prompt_blocks(replay):
    """The content of the one user message `claude` was sent."""
    (prompt,) = [c["prompt"] for c in replay.calls() if "prompt" in c]
    return prompt


async def test_an_image_is_sent_to_the_session_as_image_input(
    replay, monkeypatch, tmp_path
):
    replay.play(monkeypatch, "image")
    photo = attached(tmp_path, "photo.jpg", "image/jpeg", b"jpeg-bytes")
    request = request_to(tmp_path, attachments=[photo])
    events = await collect(SdkLauncher(cli_path=replay.cli_path), request)

    blocks = prompt_blocks(replay)
    (image,) = [b for b in blocks if b["type"] == "image"]
    assert image["source"] == {
        "type": "base64",
        "media_type": "image/jpeg",
        "data": base64.b64encode(b"jpeg-bytes").decode(),
    }
    assert blocks[0] == {"type": "text", "text": "hi"}
    assert "".join(e.text for e in events if isinstance(e, TextDelta)).startswith("A ")


async def test_another_file_is_given_to_the_session_by_path(
    replay, monkeypatch, tmp_path
):
    replay.play(monkeypatch, "reply")
    notes = attached(tmp_path, "notes.txt", "text/plain", b"remember")
    request = request_to(tmp_path, attachments=[notes])
    await collect(SdkLauncher(cli_path=replay.cli_path), request)

    blocks = prompt_blocks(replay)
    assert [b["type"] for b in blocks] == ["text", "text"]
    assert str(notes.path) in blocks[1]["text"]


async def test_attachments_with_no_words_still_start_a_turn(
    replay, monkeypatch, tmp_path
):
    replay.play(monkeypatch, "image")
    photo = attached(tmp_path, "photo.png", "image/png", b"png")
    request = StartRequest(
        agent="assistant",
        home=request_to(tmp_path).home,
        prompt="",
        attachments=[photo],
    )
    events = await collect(SdkLauncher(cli_path=replay.cli_path), request)

    assert not events[-1].is_error
    assert any(b["type"] == "image" for b in prompt_blocks(replay))
    assert all(b.get("text") != "" for b in prompt_blocks(replay))


async def test_a_turn_without_attachments_sends_its_prompt_as_plain_text(
    replay, monkeypatch, tmp_path
):
    replay.play(monkeypatch, "reply")
    await collect(SdkLauncher(cli_path=replay.cli_path), request_to(tmp_path))
    assert prompt_blocks(replay) == "hi"


async def test_a_tool_result_bigger_than_a_megabyte_does_not_break_the_turn(
    replay, monkeypatch, tmp_path
):
    """A PDF read as rendered pages comes back as one message of several megabytes."""
    lines = (CASSETTES / "reply.jsonl").read_text().splitlines()
    session = json.loads(lines[0])["session_id"]
    pages = {
        "type": "user",
        "message": {
            "role": "user",
            "content": [
                {
                    "type": "tool_result",
                    "tool_use_id": "t1",
                    "content": [{"type": "text", "text": "x" * 3_000_000}],
                }
            ],
        },
        "session_id": session,
        "parent_tool_use_id": None,
    }
    cassette = tmp_path / "big.jsonl"
    cassette.write_text("\n".join([lines[0], json.dumps(pages), *lines[1:]]) + "\n")
    monkeypatch.setenv("EA_CASSETTE", str(cassette))

    events = await collect(SdkLauncher(cli_path=replay.cli_path), request_to(tmp_path))

    assert isinstance(events[-1], Result)
    assert not events[-1].is_error
    assert TextDelta("pong") in events


async def test_the_session_is_told_when_attached_files_are_deleted(
    replay, monkeypatch, tmp_path
):
    replay.play(monkeypatch, "reply")
    notes = attached(tmp_path, "notes.txt", "text/plain", b"remember")
    request = request_to(tmp_path, attachments=[notes])
    await collect(SdkLauncher(cli_path=replay.cli_path), request)

    assert f"{KEEP_DAYS} days" in prompt_blocks(replay)[-1]["text"]
