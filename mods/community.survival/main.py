"""community.survival - Main mod entry point.

Standard hook-based mod for Axiom AI.
"""

from __future__ import annotations

from typing import Any

from axiom.kernel.context import ModContext
from axiom.logger import logger


def add_fatigue(minutes: int, event: dict[str, Any]) -> int:
    """Reducer: total time of sustained exertion since the beginning of the game."""
    return minutes + event["payload"].get("elapsed_minutes", 0) if event["type"] == "fatigue" else minutes


def build_survival_prompt_section(ctx: Any, fatigue_minutes: int = 0) -> dict[str, Any]:
    """Slot handler for axiom.turn:prompt_sections (survival guidelines)."""
    return {
        "position": "system",
        "text": (
            "SURVIVAL GUIDELINES: Pay attention to physical endurance, hunger, thirst, "
            "and fatigue. Prolonged heavy exertion or long elapsed travel should affect "
            "the character's stamina and state."
            + (f" So far: {fatigue_minutes // 60} h of sustained exertion." if fatigue_minutes else "")
        ),
        "depth": 35,
    }


def on_gather_context(data: dict[str, Any]) -> None:
    """Hook invoked when context is assembled before prompting the LLM."""
    logger.debug("[community.survival] Gathering context")


def on_after_step(ctx: Any, mod_ctx: ModContext) -> None:
    """Sustained exertion (>= 2 h in one turn) is recorded as fatigue: a typed event of
    this mod in the turn's journal (policy `events`: rewound/forked with the turn)."""
    elapsed = getattr(ctx, "elapsed_minutes", 0) or 0
    if elapsed >= 120 and getattr(ctx, "write_batch", None) is not None:
        mod_ctx.journal.emit(
            ctx,
            "fatigue",
            {
                "elapsed_minutes": elapsed,
                "note": f"[Survival] Sustained physical exertion ({elapsed} mins elapsed) causes noticeable fatigue.",
            },
            target=getattr(ctx, "player_entity_id", "player"),
        )


def init(ctx: ModContext) -> None:
    """Initialize the mod and register event hooks and slot contributions."""
    logger.info("Initializing hook mod '%s'", ctx.mod_id)
    ctx.journal.register_reducer("fatigue_minutes", add_fatigue, 0)
    ctx.contribute_slot(
        "axiom.turn:prompt_sections",
        lambda turn_ctx: build_survival_prompt_section(turn_ctx, ctx.journal.state(turn_ctx, "fatigue_minutes")),
    )
    ctx.register_hook("axiom.step:gather_context", on_gather_context)
    ctx.register_hook("axiom.step:after_step", lambda turn_ctx: on_after_step(turn_ctx, ctx))
