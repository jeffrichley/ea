"""The Memory settings: install-wide, with a per-agent override.

Read from the install's `settings.json` (`EaHome.memory_settings(agent)`):

    {"memory": {"language": "en",
                "recall": {"chars": 1500, "cards": 5, "timeout_ms": 200, ...},
                "agents": {"pepper": {"language": "fr", "recall": {"cards": 3}}}}}

`memory.agents.<agent>` is deep-merged over `memory`; a missing key keeps its default.
Each sub-section (`recall`, and `index` from the index ticket) is its own dataclass
and its own line in `MemorySettings.from_raw`, so the sections grow side by side.
"""

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class RecallSettings:
    """How recall matches and how much it may inject.

    `chars`, `cards` and `timeout_ms` are the auto-recall budgets; `typo_threshold` is
    the least similarity (0 to 1) at which an unknown word counts as a misspelt name;
    `common_zipf` is the word frequency (Zipf scale, English "will" is about 6.4) from
    which a one-word name or alias counts as a common word; `common_words` adds words
    to that set.
    """

    chars: int = 1500
    cards: int = 5
    timeout_ms: int = 200
    typo_threshold: float = 0.8
    common_zipf: float = 5.0
    common_words: tuple[str, ...] = ()
    log_days: int = 90

    @classmethod
    def from_raw(cls, raw: dict[str, Any]) -> "RecallSettings":
        """The settings in `raw` (the `recall` object), defaults for what it omits."""
        d = cls()
        return cls(
            chars=int(raw.get("chars", d.chars)),
            cards=int(raw.get("cards", d.cards)),
            timeout_ms=int(raw.get("timeout_ms", d.timeout_ms)),
            typo_threshold=float(raw.get("typo_threshold", d.typo_threshold)),
            common_zipf=float(raw.get("common_zipf", d.common_zipf)),
            common_words=tuple(str(w) for w in raw.get("common_words", d.common_words)),
            log_days=int(raw.get("log_days", d.log_days)),
        )


@dataclass(frozen=True)
class MemorySettings:
    """Everything the Memory tickets read from settings, for one agent."""

    language: str = "en"
    recall: RecallSettings = field(default_factory=RecallSettings)

    @classmethod
    def from_raw(cls, raw: dict[str, Any], agent: str) -> "MemorySettings":
        """`agent`'s settings from the `memory` object `raw`, overrides merged in."""
        merged = _merge(raw, raw.get("agents", {}).get(agent, {}))
        return cls(
            language=str(merged.get("language", cls.language)),
            recall=RecallSettings.from_raw(merged.get("recall", {})),
        )


def _merge(base: dict[str, Any], over: dict[str, Any]) -> dict[str, Any]:
    """`over` laid on `base`, objects merged key by key, anything else replaced."""
    merged = dict(base)
    for key, value in over.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = _merge(merged[key], value)
        else:
            merged[key] = value
    return merged
