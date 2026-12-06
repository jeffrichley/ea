"""`ea routine`: set up and see routines from inside a session.

A thin client over the daemon's `/agent/routines` API, with the token and exit codes of
`ea.agent_cli`. A routine is named by its id or its name.
"""

import json
import re
from typing import Any

import typer

from ea.agent_cli import call

routine_app = typer.Typer(help="Work the routines.", no_args_is_help=True)

JSON = typer.Option(False, "--json", help="Print JSON.")
FILTER = typer.Option(
    None,
    "--filter",
    help="With --on or --silence: only signals whose field matches, like assignee=writer. "
    "Repeat to require several.",
)


def _line(routine: dict[str, Any]) -> str:
    when = routine["next_fire_at"] or "-"
    return f"{routine['id']} {routine['state']} {routine['owner']} {when} {routine['name']}"


def _fields(found: dict[str, Any]) -> list[tuple[str, str]]:
    """The labelled lines `show` prints, in order; a field that is unset has none."""
    catchup = found.get("catchup") or {}
    hours = found.get("active_hours")
    fields: list[tuple[str, str | None]] = [
        ("trigger", _trigger(found["trigger"])),
        ("job", _job(found["job"])),
        ("check", found.get("check_script")),
        (
            "catch-up",
            catchup.get("policy")
            if catchup.get("policy") != "once" or catchup.get("stale_after")
            else None,
        ),
        ("stale after", _interval(catchup.get("stale_after"))),
        ("active hours", f"{hours['start']}-{hours['end']}" if hours else None),
        ("timezone", (hours or {}).get("tz") or found["trigger"].get("tz")),
        ("output", _output(found["output"])),
        ("pause_reason", found["pause_reason"]),
        (
            "consecutive failures",
            str(found["consecutive_failures"])
            if found["consecutive_failures"]
            else None,
        ),
        ("last_fired_at", found["last_fired_at"]),
    ]
    return [(label, text) for label, text in fields if text]


def _interval(value: str | None) -> str | None:
    """An ISO 8601 duration like `PT2H` or `P1DT30M` as `2h` or `1d30m`."""
    if not value:
        return None
    match = re.fullmatch(
        r"P(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+(?:\.\d+)?)S)?)?", value
    )
    if not match:
        return value
    parts = zip(match.groups(), "dhms", strict=True)
    return (
        "".join(
            f"{n.rstrip('0').rstrip('.') if '.' in n else n}{u}" for n, u in parts if n
        )
        or value
    )


def _trigger(trigger: dict[str, Any]) -> str:
    kind = trigger["type"]
    if kind == "every":
        return f"every {_interval(trigger['every'])}"
    if kind == "cron":
        return f"cron {trigger['expr']}"
    if kind == "at":
        return f"at {trigger['at']}"
    extra = "".join(f" {k}={v}" for k, v in (trigger.get("filter") or {}).items())
    if kind == "on":
        return f"on {trigger['on']}{extra}"
    if kind == "silence":
        times = ",".join(trigger["check_at"])
        return (
            f"silence {trigger['silence']}{extra} for {_interval(trigger['window'])}, "
            f"checked at {times}"
        )
    return json.dumps(trigger)


def _job(job: dict[str, Any]) -> str:
    kind = job["type"]
    if kind == "run":
        what = (
            f"playbook {job['playbook']}"
            if job.get("playbook")
            else f"prompt {job['prompt']!r}"
        )
        caps = [
            f"{label} {job[key]:g}"
            for key, label in (
                ("max_turns", "max turns"),
                ("max_seconds", "max seconds"),
            )
            if job.get(key)
        ]
        return ", ".join([f"run {what}", *caps])
    if kind == "command":
        return f"command {job['script']}, timeout {job['timeout']:g}s"
    if kind == "remind":
        return f"remind {job['title']!r}"
    return json.dumps(job)


def _output(output: dict[str, Any]) -> str:
    if output["type"] == "thread":
        title = f" ({output['title']})" if output.get("title") else ""
        return f"thread {output['thread_id']}{title}"
    return str(output["type"])


@routine_app.command("add")
def add(  # noqa: PLR0913, PLR0917 -- one flag for each thing a routine says
    at: str | None = typer.Option(
        None, "--at", help="Fire once, at a time like 2026-12-05T09:00Z."
    ),
    every: str | None = typer.Option(
        None,
        "--every",
        help="Repeat on an interval like 30m, 2h or 1d: at least 15m for a prompt or "
        "playbook run with no --check, at least 1m for --command, --remind or --check.",
    ),
    cron: str | None = typer.Option(
        None,
        "--cron",
        help='Repeat by a cron expression like "0 7 * * *", at most as often as --every allows.',
    ),
    tz: str | None = typer.Option(
        None,
        "--tz",
        help="Timezone for --cron or --check-at, like Europe/London. Default: the system's.",
    ),
    hours: str | None = typer.Option(
        None, "--hours", help="Active hours for a repeating routine, like 09:00-17:00."
    ),
    on: str | None = typer.Option(
        None,
        "--on",
        help="Fire on a signal: task.created|assigned|done|blocked|overdue, or "
        "item.<type> like item.message. Signals within a minute make one run.",
    ),
    silence: str | None = typer.Option(
        None,
        "--silence",
        help="Fire when no such signal (same names as --on, narrowed by --filter) "
        "arrived for --for. A matching signal starts the window again.",
    ),
    silence_for: str | None = typer.Option(
        None, "--for", help="With --silence: how long, like 5d, 12h or 90m."
    ),
    check_at: str | None = typer.Option(
        None,
        "--check-at",
        help="With --silence: daily check times, like 09:00,17:30 (--tz or the "
        "system's zone). Default: 09:00.",
    ),
    filter_: list[str] | None = FILTER,
    playbook: str | None = typer.Option(
        None, "--playbook", help="A playbook in your home, like playbooks/morning.md."
    ),
    prompt: str | None = typer.Option(
        None,
        "--prompt",
        help="A one-shot's inline instructions, at most 500 characters.",
    ),
    command: str | None = typer.Option(
        None,
        "--command",
        help="Instead of --prompt: a script in your home to run with no model.",
    ),
    timeout: float | None = typer.Option(
        None, "--timeout", help="Seconds a --command may run; default 60."
    ),
    max_turns: int | None = typer.Option(
        None,
        "--max-turns",
        help="With --prompt or --playbook: cap each run's turns (default 100).",
    ),
    max_seconds: float | None = typer.Option(
        None,
        "--max-seconds",
        help="With --prompt or --playbook: cap each run's time (default 900, 15 minutes).",
    ),
    remind: str | None = typer.Option(
        None,
        "--remind",
        help="Instead of --prompt: a task with this title for the principal, and a push, at each fire.",
    ),
    catchup: str | None = typer.Option(
        None,
        "--catchup",
        help="Fires missed in a sleep: 'once' (default, one run for all) or 'skip'. "
        "A one-shot always runs.",
    ),
    stale_after: str | None = typer.Option(
        None,
        "--stale-after",
        help="Skip a missed fire this overdue, like 2h: a morning brief at noon.",
    ),
    name: str | None = typer.Option(
        None, "--name", help="Default: the prompt's start."
    ),
    output: str | None = typer.Option(
        None,
        "--output",
        help="Where results go: 'thread <id>' (quote it, or thread:<id>), 'new' "
        "(a thread per run with something to say) or 'none'. "
        "Default: the thread you are in. Not for --remind, which lands on Home.",
    ),
    check: str | None = typer.Option(
        None,
        "--check",
        help="A script in your home that runs first and prints {fire, state, note} "
        "as JSON; fire false ends the fire quietly.",
    ),
    as_json: bool = JSON,
) -> None:
    """Add a routine for you: a worker session does the playbook or prompt, a reminder fires, or a script runs.

    --silence <signal> --for 5d [--filter ...] [--check-at 09:00] fires at a check
    time when nothing matching arrived in the window ("no reply from Dana in 5 days"),
    once per window.

    --on <signal> fires on each signal (never on signals your own runs cause), with
    --filter key=value to narrow them.

    A repeating routine (--every, --cron) with a prompt follows a playbook in your home;
    a one-shot (--at) may carry an inline prompt. Any trigger may be a reminder
    (--remind: one task for the principal at each fire) or run a script (--command).
    """
    body: dict[str, object] = {
        "at": at,
        "every": every,
        "cron": cron,
        "tz": tz,
        "hours": hours,
        "on": on,
        "silence": silence,
        "silence_for": silence_for,
        "check_at": check_at,
        "filter": filter_ or [],
        "playbook": playbook,
        "prompt": prompt,
        "remind": remind,
        "command": command,
        "timeout": timeout,
        "max_turns": max_turns,
        "max_seconds": max_seconds,
        "name": name,
        "output": output,
        "catchup": catchup,
        "stale_after": stale_after,
        "check": check,
    }
    routine = call("POST", "/agent/routines", body=body)
    typer.echo(json.dumps(routine) if as_json else routine["id"])


@routine_app.command("list")
def list_routines(
    owner: str | None = typer.Option(None, "--owner", help="Only this agent's."),
    as_json: bool = JSON,
) -> None:
    """Print the routines, oldest first."""
    routines = call("GET", "/agent/routines", params={"owner": owner} if owner else {})
    if as_json:
        typer.echo(json.dumps(routines))
        return
    for routine in routines:
        typer.echo(_line(routine))


@routine_app.command("show")
def show(
    routine: str = typer.Argument(..., help="Id or name."), as_json: bool = JSON
) -> None:
    """Print one routine."""
    found = call("GET", f"/agent/routines/{routine}")
    if as_json:
        typer.echo(json.dumps(found))
        return
    typer.echo(_line(found))
    for label, text in _fields(found):
        typer.echo(f"{label}: {text}")
    last = found.get("last_check")
    if last:
        detail = f" ({last['error']})" if last["error"] else ""
        typer.echo(f"last checked {last['at']}, {last['outcome']}{detail}")
    for run in found["runs"]:
        note = f" ({run['delivery_error']})" if run["delivery_error"] else ""
        typer.echo(
            f"run {run['started_at']} {run['outcome']} "
            f"delivery: {run['delivery'] or '-'}{note}"
        )
    for skip in found["skips"]:
        typer.echo(f"{skip['at']} {skip['reason']}")


@routine_app.command("rm")
def rm(routine: str = typer.Argument(..., help="Id or name.")) -> None:
    """Remove a routine; tasks it already made stay."""
    removed = call("DELETE", f"/agent/routines/{routine}")
    typer.echo(f"removed {removed['id']}")


@routine_app.command("pause")
def pause(routine: str = typer.Argument(..., help="Id or name.")) -> None:
    """Hold a routine: it never fires until resumed. Show says who paused it."""
    held = call("POST", f"/agent/routines/{routine}/pause")
    typer.echo(f"paused {held['id']}")


@routine_app.command("resume")
def resume(routine: str = typer.Argument(..., help="Id or name.")) -> None:
    """Let a paused routine fire again."""
    freed = call("POST", f"/agent/routines/{routine}/resume")
    typer.echo(f"resumed {freed['id']}")


@routine_app.command("run")
def run(routine: str = typer.Argument(..., help="Id or name.")) -> None:
    """Fire a routine now; its next scheduled fire stays. Refused if paused, skipped if running."""
    fired = call("POST", f"/agent/routines/{routine}/run")
    typer.echo(f"ran {fired['id']}")


def register(app: typer.Typer) -> None:
    """Add `routine` to the `ea` app."""
    app.add_typer(routine_app, name="routine")
