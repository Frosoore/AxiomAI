"""mods/axiom.companion/main.py

Official mod: axiom.companion (Companion mode).
Before each turn, an AI hero decides its own action, resolved with the player's
(hook `axiom.kernel:collect_intents`). The narration of the pair belongs to `axiom.turn`.
"""

from __future__ import annotations

from typing import Any

from axiom.backends.base import LLMConnectionError
from axiom.db_helpers import get_spatial_context, load_active_entities
from axiom.events import EventSourcer
from axiom.kernel.context import ModContext
from axiom.turn_contract import TurnStepContext
from axiom.logger import logger
from axiom.prompts import format_entity_stats_block
from axiom.schema import get_connection
from mods.axiom.companion.hero_prompt import build_hero_decision_prompt

_MAX_NPCS_IN_PROMPT = 3


def configured_hero_id(db_path: str) -> str | None:
    """Hero chosen by the universe (`Universe_Meta`, key companion_hero_id)."""
    try:
        with get_connection(db_path) as conn:
            row = conn.execute(
                "SELECT value FROM Universe_Meta WHERE key = 'companion_hero_id';"
            ).fetchone()
            return row[0] if row and row[0] else None
    except Exception:
        return None


def find_hero(entities: list[dict[str, Any]], target_id: str | None = None) -> dict[str, Any] | None:
    """The hero entity: `target_id`, else id "hero", else a name containing it, else the first NPC."""
    tests = (
        lambda e: target_id is not None and e["entity_id"] == target_id,
        lambda e: e["entity_id"].lower() == "hero",
        lambda e: "hero" in e.get("name", "").lower(),
        lambda e: e.get("entity_type") == "npc",
    )
    return next((e for test in tests for e in entities if test(e)), None)


def _resolve_hero_llm(step: TurnStepContext, mod_ctx: ModContext) -> Any:
    llm = step.aux_llm
    if llm is not None:
        return llm
    from axiom.config import load_config, resolve_extraction_model
    from axiom.session import resolve_llm_backend

    cfg = load_config()
    try:
        return resolve_llm_backend(cfg, model_override=resolve_extraction_model(cfg), registry=mod_ctx)
    except ValueError as err:  # settings (missing key...): tell the player, the mod is fine
        raise LLMConnectionError(str(err)) from err


def _hero_memories(step: TurnStepContext, mod_ctx: ModContext, hero_name: str) -> list[str]:
    said = " ".join(step.intents.values())
    known: list[str] = []
    memory = mod_ctx.get_service("living_memory")
    if memory is not None:
        try:
            known = memory.facts_about(step.db_path, step.save_id, step.turn_id, said)
            story = getattr(memory, "story_so_far", lambda *_a: "")(step.db_path, step.save_id, step.turn_id)
            if story:
                known = [f"The story so far: {story}", *known]
        except Exception:
            logger.debug("[axiom.companion] Living memory failed.", exc_info=True)
    search = step.vector_memory or mod_ctx.get_service("rag")
    if search is None:
        return known
    try:
        found = search.query(step.save_id, hero_name, k=2)
    except Exception:
        logger.debug("[axiom.companion] Memory query failed.", exc_info=True)
        return known
    return known + [r["text"] for r in found if r.get("chunk_type") != "lore"]


def decide_hero_action(
    step: TurnStepContext, mod_ctx: ModContext, hero: dict[str, Any], entities: list[dict[str, Any]]
) -> str:
    """Ask the hero's AI what it does this turn, knowing the other actors' intents."""
    player_name, player_persona = "Player", ""
    try:
        with get_connection(step.db_path) as conn:
            row = conn.execute(
                "SELECT player_name, player_persona FROM Saves WHERE save_id = ?;", (step.save_id,)
            ).fetchone()
        if row:
            player_name, player_persona = row["player_name"], row["player_persona"]
    except Exception:
        logger.debug("[axiom.companion] Player name/persona load failed; using defaults.", exc_info=True)

    hero_id = hero["entity_id"]
    # The real player id is derived from the name (TICKET-043): first non-hero actor.
    player_id = next((eid for eid in step.intents if eid != hero_id), "player")
    all_stats = EventSourcer(step.db_path).read_all_stats(step.save_id)
    names = {e["entity_id"]: e.get("name", e["entity_id"]) for e in entities}
    types = {e["entity_id"]: e.get("entity_type", "unknown") for e in entities}
    names.setdefault(player_id, player_name)
    types.setdefault(player_id, "player")

    # The hero, the player and a few NPCs of the same place.
    shown = [hero_id, player_id]
    location = all_stats.get(player_id, {}).get("Location", "")
    if location:
        shown += [
            eid for eid in names
            if types[eid] == "npc" and eid != hero_id
            and all_stats.get(eid, {}).get("Location", "").lower() == location.lower()
        ][:_MAX_NPCS_IN_PROMPT]

    intents = {}
    for eid, intent in step.intents.items():
        name = names.get(eid, eid)
        intents[player_name if name.lower() == "player" else name] = intent

    prompt = build_hero_decision_prompt(
        hero_name=hero.get("name", "Hero"),
        hero_persona=hero.get("description", ""),
        hero_stats=format_entity_stats_block([
            {"entity_id": eid, "name": names[eid], "entity_type": types[eid], "stats": all_stats.get(eid, {})}
            for eid in shown
        ]),
        history=list(step.history or []),
        rag_chunks=_hero_memories(step, mod_ctx, hero.get("name", "Hero")),
        spatial_context=get_spatial_context(step.db_path, location) if location else None,
        current_intents=intents,
        player_name=player_name,
        player_persona=player_persona,
    )
    return _resolve_hero_llm(step, mod_ctx).complete(prompt, max_tokens=300).narrative_text.strip()


def on_collect_intents(step: TurnStepContext, mod_ctx: ModContext) -> None:
    """Hook: axiom.kernel:collect_intents."""
    if step.mode != "Companion":
        return
    on_status = step.on_status or (lambda _message: None)
    on_status("Consulting Hero IA…")
    entities = load_active_entities(step.db_path)
    hero = find_hero(entities, configured_hero_id(step.db_path))
    if hero is None:
        return
    action = decide_hero_action(step, mod_ctx, hero, entities)
    step.intents[hero["entity_id"]] = action
    step.hero_entity_id = hero["entity_id"]
    on_status(f"Hero decides: {action[:30]}…")


def init(ctx: ModContext) -> None:
    """Entry point for axiom.companion mod."""
    ctx.register_hook("axiom.kernel:collect_intents", lambda step: on_collect_intents(step, ctx))
