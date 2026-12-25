"""community.duel - the dice are thrown before the story is written.

An AI that is asked "who wins?" lets the player win. Here it is told who wins if there is a fight,
and only says afterwards whether there was one.
"""

from __future__ import annotations

import random
from typing import Any

from axiom.kernel.context import ModContext


def roll(save_id: str, turn: int) -> tuple[int, int]:
    """The dice of the player and of the opponent: the same for a turn played again."""
    dice = random.Random(f"{save_id}:{turn}")
    return dice.randint(1, 6), dice.randint(1, 6)


def told(mine: int, theirs: int) -> str:
    result = "wins" if mine > theirs else "loses" if mine < theirs else "neither wins nor loses"
    return (f"DUEL: if the player character fights someone in this reply, they roll {mine} against {theirs}: "
            f"the player character {result}. Tell the fight that way, without the numbers. No fight: ignore this line.")


def init(ctx: ModContext) -> None:
    ctx.journal.register_reducer(
        "last", lambda last, event: {**event["payload"], "turn": event["step"]} if event["type"] == "duel" else last, {})

    def section(turn_ctx: Any) -> dict[str, Any]:
        dice = roll(turn_ctx.save_id, turn_ctx.turn_id)
        if getattr(turn_ctx, "is_regeneration", False):  # another telling of a fight that is recorded
            last = ctx.journal.state_at(turn_ctx.db_path, turn_ctx.save_id, "last", at_step=turn_ctx.turn_id)
            if last.get("turn") == turn_ctx.turn_id:
                dice = last["mine"], last["theirs"]
        return {"position": "post_history", "text": told(*dice)}

    def fought(value: Any, turn_ctx: Any) -> None:
        if value is True:  # an AI answers anything: only a clear yes counts
            mine, theirs = roll(turn_ctx.save_id, turn_ctx.turn_id)
            ctx.journal.emit(turn_ctx, "duel", {"mine": mine, "theirs": theirs})

    def show(text: str, turn_ctx: Any) -> str:
        """Under the story, and again under another version of it: what the turn recorded."""
        if getattr(turn_ctx, "is_regeneration", False):
            last = ctx.journal.state_at(turn_ctx.db_path, turn_ctx.save_id, "last", at_step=turn_ctx.turn_id)
        else:
            last = ctx.journal.state(turn_ctx, "last")
        if last.get("turn") != turn_ctx.turn_id:
            return text
        return f"{text.rstrip()}\n\n🎲 {last['mine']} – {last['theirs']}"

    ctx.contribute_slot("axiom.turn:prompt_sections", section)
    ctx.contribute_slot("axiom.turn:output_fields", {
        "name": "duel", "schema": False, "handler": fought,
        "instruction": "true only if the player character fought someone in this reply."})
    ctx.contribute_slot("axiom.turn:final_text_filter", show)
