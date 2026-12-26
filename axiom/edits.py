"""axiom/edits.py

Tells the mods that a played game was changed outside a turn (DOC §6.1): a message was
edited, another variant chosen or generated, the save corrected or story canonized.
Called once the change is committed, by the function that wrote it.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

NARRATIVE_EDITED = "axiom.session:on_narrative_edited"
STATE_EDITED = "axiom.session:on_state_edited"


@dataclass(frozen=True)
class NarrativeEdit:
    """The narration of a played turn now reads `text`."""

    db_path: str
    save_id: str
    turn_id: int
    text: str


@dataclass(frozen=True)
class StateEdit:
    """The state of a save was changed, as of `turn_id`. `parts` names what changed:
    "entities" (stats or characters), "session_lore", or a mod's section ("inventory"...)."""

    db_path: str
    save_id: str
    turn_id: int
    parts: tuple[str, ...]


def _notify(hook: str, edit: Any) -> None:
    from axiom.kernel.registry import get_active_registry

    registry = get_active_registry()
    if registry is not None:
        registry.invoke_hook(hook, edit)


def active_text(payload: Any) -> str:
    """Text shown to the player for a `narrative_text` payload (active variant)."""
    if not isinstance(payload, dict):
        return str(payload)
    variants = payload.get("variants")
    if not variants:
        return str(payload.get("text", ""))
    active = int(payload.get("active", 0) or 0)
    return str(variants[active if 0 <= active < len(variants) else 0])


def notify_narrative_edited(db_path: str, save_id: str, turn_id: int, payload: Any) -> None:
    _notify(NARRATIVE_EDITED, NarrativeEdit(str(db_path), save_id, turn_id, active_text(payload)))


def notify_state_edited(db_path: str, save_id: str, turn_id: int, parts: list[str]) -> None:
    if parts:
        _notify(STATE_EDITED, StateEdit(str(db_path), save_id, turn_id, tuple(parts)))
