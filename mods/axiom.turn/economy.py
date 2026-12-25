"""mods/axiom.turn/economy.py

What the narrator is told of the world, as short as the player asked (option
``axiom.turn:world``). The rules, the scene, the player and who is there are never cut: only
the background, far from the scene. What is left out is chosen by the place, not by the
action: the beginning of the prompt stays the same from one turn to the next, and AIs read
again only what changed.
"""

from __future__ import annotations

import re
from typing import Any

from axiom.options import option_value

#: option -> characters of background, lore entries, characters of each, of somebody absent
_ROOM = {"main": (8000, 4, 600, 350), "minimum": (3500, 2, 400, 150)}


def cut(text: str, limit: int) -> str:
    """The beginning of a text, up to the end of a sentence."""
    text = str(text or "").strip()
    if len(text) <= limit:
        return text
    ends = [m.end() for m in re.finditer(r"[.!?。！？](?=\s|$)|[。！？]", text[:limit])]
    return text[:ends[-1]] if ends and ends[-1] > limit // 3 else text[:limit].rsplit(" ", 1)[0] + "…"


def _names_of_the_place(ctx: Any) -> set[str]:
    from axiom.db_helpers import name_words
    return {w for w in name_words((ctx.spatial_context or {}).get("breadcrumb", "")) if len(w) > 3}


def short_background(text: str, room: int, place: set[str], stats: set[str]) -> str:
    """The paragraphs of ``text`` that fit: its beginning, its rules, the place, then the rest."""
    parts = [p for p in re.split(r"\n\s*\n", str(text or "").strip()) if p.strip()]
    if len("\n\n".join(parts)) <= room or len(parts) < 2:
        return str(text or "").strip()

    def rank(index: int) -> int:
        words = set(re.findall(r"\w+", parts[index].lower()))
        if index == 0 or re.search(r"\bRULES?\b|\bR[ÈE]GLES?\b|\bMUST\b|\bNEVER\b", parts[index][:120]):
            return 0
        if words & stats and re.search(r"\d", parts[index]):
            return 0  # how the numbers of this world move
        return 1 if words & place else 2

    kept: set[int] = set()
    left = room
    for index in sorted(range(len(parts)), key=lambda i: (rank(i), i)):
        if rank(index) == 0 or len(parts[index]) <= left:
            kept.add(index)
            left -= len(parts[index])
    dropped = [re.split(r"[.:\n(]", parts[i].strip("#* "))[0].strip()[:60] for i in range(len(parts)) if i not in kept]
    note = f"(Also part of this world, not told here: {'; '.join(d for d in dropped if d)}.)" if dropped else ""
    return "\n\n".join([*(parts[i] for i in sorted(kept)), *([note] if note else [])])


def world_of(ctx: Any) -> dict[str, Any]:
    """``system``, ``lore``, ``entries`` and ``describe(entity_id)`` for the prompt of this turn."""
    system, lore, entries = ctx.universe_system_prompt or "", ctx.global_lore or "", ctx.lore_book_subset
    about = ctx.id_to_description
    room = _ROOM.get(option_value("axiom.turn:world", "all"))
    if room is None:
        return {"system": system, "lore": lore, "entries": entries, "describe": lambda eid: about.get(eid, "")}
    background, many, each, absent = room
    place = _names_of_the_place(ctx)
    stats = {str(d.get("name")).lower() for d in ctx.stat_definitions.values() if d.get("name")}
    total = max(1, len(system) + len(lore))
    here = str((ctx.all_stats.get(ctx.player_entity_id) or {}).get("Location") or "")

    def describe(eid: str) -> str:
        there = ctx.id_to_type.get(eid) == "player" or eid in (ctx.player_entity_id, ctx.hero_entity_id) or (
            here and (ctx.all_stats.get(eid) or {}).get("Location") == here)
        return about.get(eid, "") if there else cut(about.get(eid, ""), absent)

    return {
        "system": short_background(system, background * len(system) // total, place, stats),
        "lore": short_background(lore, background * len(lore) // total, place, stats),
        "entries": [{**e, "content": cut(e.get("content", ""), each)} for e in entries[:many]],
        "describe": describe,
    }


def last_turns(history: list[Any]) -> list[Any]:
    """The turns told again to the narrator; memory brings back what is older."""
    from axiom.prompts import HISTORY_TURN_CAP
    turns = int(option_value("axiom.turn:history", HISTORY_TURN_CAP))
    return history[-2 * turns:] if turns < HISTORY_TURN_CAP else history
