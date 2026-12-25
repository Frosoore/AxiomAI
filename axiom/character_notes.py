"""axiom/character_notes.py

What mods add to the card of a character (slot ``axiom.world:character_notes``).
"""

from __future__ import annotations

from typing import Any

SLOT = "axiom.world:character_notes"


def character_notes(db_path: str, save_id: str, player_id: str = "player") -> dict[str, list[dict[str, str]]]:
    """{entity_id: [{"title", "text", "detail", "tone"}]}: a line, its explanation, and "good", "bad" or ""."""
    from axiom.kernel.registry import get_active_registry

    registry = get_active_registry()
    found: dict[str, list[dict[str, str]]] = {}
    for mod_id, notes in registry.get_slot_entries(SLOT) if registry is not None else []:
        try:
            for eid, note in (notes(str(db_path), save_id, player_id) or {}).items():
                found.setdefault(str(eid), []).append({k: str(note.get(k) or "") for k in ("title", "text", "detail", "tone")})
        except (Exception, SystemExit) as err:
            registry.report_fault(mod_id, f"slot '{SLOT}'", err)
    return found
