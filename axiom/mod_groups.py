"""axiom/mod_groups.py - where the windows list a mod: a player looks for "the inventory", not for
a provider of model or a turn pipeline."""

from __future__ import annotations

from pathlib import Path

from axiom.kernel.manifest import ModManifest

GROUPS = ("added", "game", "tools", "technical")  # texts: mods_group_<name>

_TOOLS = {"help_system", "mod_creator", "sillytavern_import", "options"}
_TECHNICAL = {
    "user_interface", "llm_providers", "turn_pipeline", "world_model", "stat_dynamics", "vector_memory",
}


def mod_group(manifest: ModManifest, path: Path) -> str:
    """One of ``GROUPS``: added by the player, part of the game, a tool, or the machinery."""
    from axiom.kernel.store import is_removable

    provides = set(manifest.ordering.provides)
    if provides & _TECHNICAL:
        return "technical"
    if is_removable(path):
        return "added"
    return "tools" if provides & _TOOLS else "game"
