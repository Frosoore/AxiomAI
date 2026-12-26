"""mods/axiom.help_system/tutorials.py

The tutorials: what each step shows, and where. The desktop and the site read this list; the
words are in ``locales/*.json``: ``tuto_<tutorial>_t`` (title), ``tuto_<tutorial>_d`` (one line),
``tuto_<tutorial>_<step>_t`` and ``tuto_<tutorial>_<step>``. In a text, ``[[key]]`` is the words of
that button of the interface.

A step: (name, screen, what to surround on it, "" for nothing). Screens: ``hub``, ``setup``,
``tabletop``, ``creator:<page>``, ``settings:<page>``, ``mods``, ``make``. What to surround is a reference
of the help (``PAGES``), or a name that both interfaces know.
"""

from __future__ import annotations

import re
from typing import Any, Callable

MOD_ID = "axiom.help_system"

TUTORIALS: dict[str, tuple[tuple[str, str, str], ...]] = {
    "start": (
        ("welcome", "hub", ""),
        ("ai", "settings:ai", "settings.pages"),
        ("test", "settings:ai", "settings.test_connection"),
        ("look", "settings:general", "settings.language"),
        ("help", "hub", "app.menu"),
    ),
    "play": (
        ("world", "hub", "hub.card_play"),
        ("hero", "setup", "setup.player_name"),
        ("mode", "setup", "setup.difficulty"),
        ("act", "tabletop", "tabletop.chat_input"),
        ("sheet", "tabletop", "tabletop.sidebar_stats"),
        ("travel", "tabletop", "tabletop.travel"),
        ("fix", "tabletop", "tabletop.changes"),
        ("back", "tabletop", "tabletop.undo"),
        ("resume", "hub", "hub.resume"),
    ),
    "world": (
        ("new", "hub", "hub.create"),
        ("pages", "creator:meta", "creator.pages"),
        ("essential", "creator:meta", "creator_meta.world_lore"),
        ("people", "creator:entities", ""),
        ("map", "creator:map", ""),
        ("rules", "creator:rules", ""),
        ("questions", "creator:setup", ""),
        ("ai", "creator:populate", ""),
        ("check", "creator:meta", "creator.check"),
        ("share", "hub", "hub.card_menu"),
    ),
    "settings": (
        ("pages", "settings:general", "settings.pages"),
        ("ai", "settings:ai", ""),
        ("speed", "settings:options", ""),
        ("memory", "settings:memory", ""),
        ("images", "settings:image", ""),
        ("story", "settings:story", "settings.basic_prompt"),
    ),
    "mods": (
        ("what", "mods", ""),
        ("switch", "mods", "mods.list"),
        ("try", "mods", "mods.list"),
        ("install", "mods", "mods.install"),
        ("problem", "mods", ""),
    ),
    "make": (
        ("idea", "make", ""),
        ("ask", "make", "make.prompt"),
        ("read", "make", "make.go"),
        ("change", "mods", "mods.change"),
        ("folder", "mods", "mods.folder"),
        ("share", "mods", ""),
    ),
    "trouble": (
        ("silent", "settings:ai", "settings.test_connection"),
        ("wrong", "tabletop", "tabletop.changes"),
        ("story", "tabletop", "tabletop.undo"),
        ("slow", "settings:options", ""),
        ("lost", "hub", "hub.card_saves"),
    ),
}


def all_keys() -> list[str]:
    """Every key that the locales must hold."""
    keys = [f"tuto_{name}" for name in ("title", "intro", "show", "steps", "list", "none")]
    for tutorial, steps in TUTORIALS.items():
        keys += [f"tuto_{tutorial}_t", f"tuto_{tutorial}_d"]
        for name, _screen, _shown in steps:
            keys += [f"tuto_{tutorial}_{name}_t", f"tuto_{tutorial}_{name}"]
    return keys


def fill(text: str, words: Callable[[str], str]) -> str:
    """The text with the words written on the buttons it names."""
    return re.sub(r"\[\[(\w+)\]\]", lambda m: words(m[1]).replace("&", "").rstrip("….:： "), text)


def done(config: Any) -> list[str]:
    """The tutorials that the player went through."""
    mine = (config.mod_settings or {}).get(MOD_ID)
    names = mine.get("tutorials_done") if isinstance(mine, dict) else None
    return [name for name in names if name in TUTORIALS] if isinstance(names, list) else []


def mark_done(name: str) -> None:
    from axiom.config import load_config, save_config

    config = load_config()
    if name not in TUTORIALS or name in done(config):
        return
    mine = config.mod_settings.get(MOD_ID)
    config.mod_settings[MOD_ID] = {**(mine if isinstance(mine, dict) else {}), "tutorials_done": [*done(config), name]}
    save_config(config)
