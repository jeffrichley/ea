"""Features: the parts of ea a principal turns on or off (mail, calendar, drive, backup).

A feature is **off** (the principal has not asked for it), **pending** (asked for, but
its connection is not verified: `missing` names the step) or **on**. It is one row in
the daemon's settings (`feature.<name>`); every change of state is logged in
`feature_flips` and raised as a `feature.changed` signal.

- Only the principal turns one on or off (`ea feature on|off`).
- Turning one on runs its **verifier** (`Features.verifiers[name]`, returns None when the
  connection works, else the missing step). Unverified: it stays pending.
- A connect flow that finishes calls `Features.connected(name)`: a pending feature whose
  connection now verifies becomes on. Nothing here ever lowers a feature: a feature that
  breaks stays on and its calls fail loudly.
- Not on (off or pending): the daemon refuses the feature's verbs (`gate`, exit 4),
  `ea` leaves them out of `--help` and `ea whoami`, and routines that need it are
  paused with the reason "needs <feature>" (`sync_routines`), to resume when it is on.
"""

import json
from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal, cast

import sqlalchemy as sa

from ea.api_common import refuse
from ea.routine_triggers import OnSignal
from ea.store import ACTIVE, PAUSED, Store, feature_flips_table

if TYPE_CHECKING:
    from ea.routines import Routine, Routines
    from ea.signals import Signals

State = Literal["off", "pending", "on"]
OFF: State = "off"
PENDING: State = "pending"
ON: State = "on"
KEY = "feature.{}"
NEEDS = "needs "  # a routine paused for a feature has the reason "needs <feature>"

# Feature name -> the step a principal does to connect it (what `pending` shows until a
# verifier says the connection works).
FEATURES: dict[str, str] = {
    "mail": "connect a mailbox: `ea secret set mail-<account> --for <agent>`",
    "calendar": "connect a calendar: `ea connect google`",
    "drive": "connect a drive: `ea connect google`",
    "offsite-backup": "set up the off-box backup: `ea doctor` names the step",
}

# A routine on a signal with one of these prefixes needs the feature. Later tickets add
# their signals here (`mail.received` -> mail); a routine can need more through
# `routine_needs`.
SIGNAL_FEATURES: dict[str, str] = {
    "mail.": "mail",
    "calendar.": "calendar",
    "drive.": "drive",
}

Verifier = Callable[[], str | None]


@dataclass(frozen=True)
class FeatureState:
    """A feature's standing; `missing` is the next step while it is pending."""

    name: str
    state: State
    missing: str | None = None


def routine_needs(routine: "Routine") -> set[str]:
    """The features a routine needs: the ones its trigger's signal belongs to."""
    trigger = routine.trigger
    if isinstance(trigger, OnSignal):
        return {
            feature
            for prefix, feature in SIGNAL_FEATURES.items()
            if trigger.on.startswith(prefix)
        }
    return set()


class Features:
    """Feature states in the daemon store, and what follows from a change."""

    def __init__(
        self,
        store: Store,
        signals: "Signals",
        routines: "Routines",
        verifiers: dict[str, Verifier] | None = None,
    ) -> None:
        """Keep states in `store`; flips raise signals and pause or resume routines."""
        self._store = store
        self._signals = signals
        self._routines = routines
        self.verifiers: dict[str, Verifier] = verifiers if verifiers is not None else {}
        routines.hold_reason = self._hold_reason

    def names(self) -> list[str]:
        """Every feature, in a fixed order."""
        return list(FEATURES)

    def require_known(self, name: str) -> None:
        """Refuse a name that is no feature."""
        if name not in FEATURES:
            raise refuse(422, f"no feature {name}: one of {', '.join(FEATURES)}")

    def get(self, name: str) -> FeatureState:
        """A feature's state (off until the principal turns it on)."""
        self.require_known(name)
        raw = self._store.setting(KEY.format(name))
        if raw is None:
            return FeatureState(name, OFF)
        data = json.loads(raw)
        return FeatureState(name, cast("State", data["state"]), data.get("missing"))

    def all(self) -> list[FeatureState]:
        """Every feature's state."""
        return [self.get(name) for name in FEATURES]

    def off(self) -> set[str]:
        """The features that are not on."""
        return {f.name for f in self.all() if f.state != ON}

    def _verify(self, name: str) -> str | None:
        verifier = self.verifiers.get(name)
        if verifier is None:
            return FEATURES[name]
        return verifier()

    def _set(
        self, name: str, state: State, missing: str | None, by: str
    ) -> FeatureState:
        """Keep the new state; on a change, log it, raise the signal, sync routines."""
        before = self.get(name)
        after = FeatureState(name, state, missing)
        if after == before:
            return after
        self._store.set_setting(
            KEY.format(name), json.dumps({"state": state, "missing": missing})
        )
        with self._store.engine.begin() as conn:
            conn.execute(
                sa.insert(feature_flips_table).values(
                    feature=name,
                    state=state,
                    missing=missing,
                    by=by,
                    at=self._store.now().isoformat(),
                )
            )
        if state != before.state:
            self._signals.record(
                "feature.changed",
                {"feature": name, "state": state, "by": by},
                f"{name} is now {state}",
            )
        self.sync_routines()
        return after

    def turn_on(self, name: str, by: str = "principal") -> FeatureState:
        """Turn a feature on if its connection verifies; else leave it pending."""
        self.require_known(name)
        missing = self._verify(name)
        if missing is None:
            return self._set(name, ON, None, by)
        return self._set(name, PENDING, missing, by)

    def turn_off(self, name: str, by: str = "principal") -> FeatureState:
        """Turn a feature off; its data, secrets and cursors stay."""
        self.require_known(name)
        return self._set(name, OFF, None, by)

    def connected(self, name: str, by: str = "connect") -> FeatureState:
        """A connect flow finished: a pending feature that now verifies becomes on.

        Never lowers a feature, and never raises an off one (the principal has not
        asked for it). A pending one that still fails keeps its (new) missing step.
        """
        current = self.get(name)
        if current.state != PENDING:
            return current
        missing = self._verify(name)
        if missing is None:
            return self._set(name, ON, None, by)
        return self._set(name, PENDING, missing, by)

    def require_on(self, name: str) -> None:
        """Refuse (403, exit 4) a verb of a feature that is not on, naming the next step."""
        current = self.get(name)
        if current.state == ON:
            return
        if current.state == PENDING:
            raise refuse(
                403,
                f"{name} is not connected yet ({current.missing}): "
                "ask the principal to finish it",
            )
        raise refuse(
            403, f"{name} is off: ask the principal to run `ea feature on {name}`"
        )

    def gate(self, name: str) -> Callable[[], None]:
        """A route dependency that runs `require_on(name)`."""

        def gated() -> None:
            self.require_on(name)

        return gated

    def flips(self, feature: str | None = None) -> list[dict[str, str | None]]:
        """The log of flips, oldest first."""
        stmt = sa.select(feature_flips_table).order_by(feature_flips_table.c.id)
        if feature is not None:
            stmt = stmt.where(feature_flips_table.c.feature == feature)
        with self._store.engine.connect() as conn:
            return [
                {
                    "feature": r.feature,
                    "state": r.state,
                    "missing": r.missing,
                    "by": r.by,
                    "at": r.at,
                }
                for r in conn.execute(stmt)
            ]

    def _blocking(self, routine: "Routine") -> list[str]:
        not_on = self.off()
        return sorted(routine_needs(routine) & not_on)

    def _hold_reason(self, routine: "Routine") -> str | None:
        blocking = self._blocking(routine)
        return f"{NEEDS}{blocking[0]}" if blocking else None

    def sync_routines(self) -> None:
        """Pause active routines that need a feature not on; resume the ones it frees.

        Only a routine paused for a feature ("needs <feature>") is resumed: one paused
        by an agent or a rate limit stays paused.
        """
        for routine in self._routines.list_all():
            reason = self._hold_reason(routine)
            if routine.state == ACTIVE and reason:
                self._routines.hold(routine, reason)
            elif (
                routine.state == PAUSED
                and routine.pause_reason
                and routine.pause_reason.startswith(NEEDS)
            ):
                if reason is None:
                    self._routines.resume(routine)
                elif reason != routine.pause_reason:
                    self._routines.rehold(routine, reason)
