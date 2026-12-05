"""The weekly memory-hygiene routine every agent has.

`ea setup` runs before the daemon, so setup only writes the playbook into the
Assistant's home; the daemon creates each home's routine row when it starts.
"""

from importlib import resources
from pathlib import Path

from ea.routine_jobs import RunJob
from ea.routine_triggers import CronTrigger
from ea.routines import NewRoutine, Routines

HYGIENE_ROUTINE = "memory hygiene"
HYGIENE_PLAYBOOK = "playbooks/memory-hygiene.md"
HYGIENE_CRON = "0 3 * * 0"  # Sunday 03:00


def hygiene_playbook_text() -> str:
    """The playbook every home gets."""
    return (resources.files("ea") / "templates" / HYGIENE_PLAYBOOK).read_text()


def ensure_hygiene_routines(routines: Routines, agents_root: Path) -> None:
    """Give each home its playbook and its weekly routine; one a home already has stays.

    A routine is the home's own if one is named `memory hygiene`, whatever its state, so
    a paused one is not brought back and a re-run adds none.
    """
    if not agents_root.is_dir():
        return
    for home in sorted(p for p in agents_root.iterdir() if p.is_dir()):
        playbook = home / HYGIENE_PLAYBOOK
        if not playbook.exists():
            playbook.parent.mkdir(parents=True, exist_ok=True)
            playbook.write_text(hygiene_playbook_text())
        if any(r.name == HYGIENE_ROUTINE for r in routines.list_all(home.name)):
            continue
        routines.create(
            NewRoutine(
                owner=home.name,
                name=HYGIENE_ROUTINE,
                trigger=CronTrigger(expr=HYGIENE_CRON, tz=None),
                job=RunJob(playbook=HYGIENE_PLAYBOOK),
            )
        )
