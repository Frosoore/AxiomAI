"""axiom/kernel/settings.py

The kernel's only contact with the application's configuration: it reads and writes
the mods' settings, nothing else of what the application stores there.
"""

from __future__ import annotations

from typing import Any, Protocol


class ModSettings(Protocol):
    """What the kernel needs of a configuration object (`AppConfig` in Axiom)."""

    mod_settings: dict[str, dict[str, Any]]


class EmptySettings:
    """No configuration: every mod gets its defaults."""

    def __init__(self) -> None:
        self.mod_settings: dict[str, dict[str, Any]] = {}


def load_config() -> Any:
    from axiom import config
    return config.load_config()


def save_config(settings: Any) -> None:
    from axiom import config
    config.save_config(settings)


def current_language() -> str:
    return getattr(load_config(), "language", "en")
