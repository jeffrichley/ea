"""Record launcher sessions against real Claude into cassettes, for review.

`just record <name>...` runs each named scenario through `SdkLauncher` on the cheap
model, with a recording proxy standing in for `claude`, then scrubs what `claude` wrote
and saves it as `tests/cassettes/<name>.jsonl`, which `tests/replay_claude.py` plays
back. It spends the logged-in subscription, so it is never run in CI; read the cassette
before committing it.

Recorded here: `reply`, `tool_use`, `error`. Two cassettes are edited by hand from a
recorded one, since the real thing cannot be provoked on demand: `rate_limit` (a
`rate_limit_event` whose status is `rejected`) and `hang` (a session that stops
mid-turn, with `replay` directives; see `tests/replay_claude.py`).
"""

import argparse
import asyncio
import json
import os
import re
import stat
import sys
import tempfile
from pathlib import Path
from typing import Any

from ea.launcher import Caps, StartRequest
from ea.sdk_launcher import SdkLauncher

CHEAP_MODEL = "haiku"
CASSETTES = Path(__file__).resolve().parent.parent / "tests" / "cassettes"
BOGUS_SESSION = "00000000-0000-4000-8000-000000000000"

# name -> (prompt, resume id)
SCENARIOS: dict[str, tuple[str, str | None]] = {
    "reply": ("Reply with exactly the word: pong", None),
    "tool_use": (
        "Run the shell command `echo hello` with the Bash tool, then say done.",
        None,
    ),
    "error": ("Reply with the word: pong", BOGUS_SESSION),
}

# What the recorded stdout is cut down to: the types a launcher reads.
KEEP_TYPES = {"stream_event", "assistant", "user", "result", "rate_limit_event"}
INIT_KEYS = ("type", "subtype", "session_id", "model", "cwd")
DROP_KEYS = {
    "written_at",
    "timestamp",
    "credential_expires_at",
    "messaging_socket_path",
    "request_id",
    "api_message_id",
    "ttft_ms",
    "ttft_stream_ms",
}
UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
ID = re.compile(r"\b(?:msg|req|toolu)_[0-9A-Za-z]+")

PROXY = """#!{python}
import os, subprocess, sys
out = open(os.environ["EA_RECORD_OUT"], "wb")
child = subprocess.Popen([os.environ["EA_REAL_CLAUDE"], *sys.argv[1:]], stdout=subprocess.PIPE)
for line in child.stdout:
    out.write(line); out.flush()
    sys.stdout.buffer.write(line); sys.stdout.buffer.flush()
sys.exit(child.wait())
"""


def scrub(lines: list[str], private: list[str]) -> list[dict[str, Any]]:
    """Cut recorded stdout down to what a launcher reads, with nothing personal in it."""
    seen: dict[str, str] = {}

    def fake(match: re.Match[str]) -> str:
        return seen.setdefault(
            match.group(), f"{len(seen) + 1:08x}-0000-4000-8000-000000000000"
        )

    def clean(value: Any) -> Any:  # noqa: ANN401 - JSON values are arbitrary
        if isinstance(value, dict):
            return {k: clean(v) for k, v in value.items() if k not in DROP_KEYS}
        if isinstance(value, list):
            return [clean(v) for v in value]
        if isinstance(value, str):
            for secret in sorted(private, key=len, reverse=True):
                value = value.replace(secret, "/scrubbed")
            return ID.sub("id_scrubbed", UUID.sub(fake, value))
        return value

    kept: list[dict[str, Any]] = []
    for line in lines:
        obj = json.loads(line)
        if obj.get("type") == "system" and obj.get("subtype") == "init":
            kept.append(clean({k: obj[k] for k in INIT_KEYS if k in obj}))
        elif obj.get("type") in KEEP_TYPES:
            kept.append(clean(obj))
    return kept


async def record(name: str, work: Path) -> list[str]:
    """Run scenario `name` through the SDK launcher and return what `claude` wrote."""
    prompt, resume_id = SCENARIOS[name]
    proxy = work / "claude"
    proxy.write_text(PROXY.format(python=sys.executable))
    proxy.chmod(proxy.stat().st_mode | stat.S_IEXEC)
    os.environ["EA_RECORD_OUT"] = str(work / "stdout.jsonl")
    os.environ["EA_REAL_CLAUDE"] = os.environ.get("EA_REAL_CLAUDE", "claude")
    launcher = SdkLauncher(default_model=CHEAP_MODEL, cli_path=proxy)
    request = StartRequest(
        agent="recorder",
        home=work / "home",
        prompt=prompt,
        caps=Caps(max_turns=4, max_seconds=120),
        resume_id=resume_id,
    )
    async for event in launcher.start(request):
        print(name, event)
    return (work / "stdout.jsonl").read_text().splitlines()


def main() -> None:
    """Record each scenario named on the command line."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("names", nargs="+", choices=sorted(SCENARIOS))
    for name in parser.parse_args().names:
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            lines = asyncio.run(record(name, work))
            private = [str(work), str(work.resolve()), str(Path.home())]
            CASSETTES.mkdir(parents=True, exist_ok=True)
            target = CASSETTES / f"{name}.jsonl"
            target.write_text(
                "".join(json.dumps(o) + "\n" for o in scrub(lines, private))
            )
            print(f"wrote {target}")


if __name__ == "__main__":
    main()
