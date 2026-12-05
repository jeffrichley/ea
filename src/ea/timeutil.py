"""Time as ea keeps and reads it: stored stamps, and the machine's own timezone."""

import os
from datetime import UTC, datetime
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


def iso(when: datetime) -> str:
    """A time as the store keeps it: UTC, so the strings sort as times do."""
    return when.astimezone(UTC).isoformat()


def system_timezone() -> ZoneInfo:
    """The machine's timezone: `TZ`, else `/etc/localtime`'s zone, else UTC.

    The one place that decides it: routines' schedules and quiet hours both read it.
    """
    name = os.environ.get("TZ", "").lstrip(":")
    if not name:
        link = Path("/etc/localtime")
        target = str(link.resolve()) if link.exists() else ""
        name = target.partition("zoneinfo/")[2]
    try:
        return ZoneInfo(name or "UTC")
    except (ZoneInfoNotFoundError, ValueError):
        return ZoneInfo("UTC")
