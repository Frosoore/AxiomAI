"""axiom.regenerate — regenerating a narrative variant.

Replays turn `turn_id` with the same player message to produce a **new
variant** of the narrative text (without re-evaluating rules or stats), then
appends it to the turn's multiverse payload in the `Event_Log`
(`{"active": idx, "variants": [...]}`).

The text itself is written by the installed turn pipeline (hook
`axiom.kernel:regenerate_step` of `axiom.turn`, `axiom.minimal_chat`...); this module
prepares the step and stores the variant.

Zero Qt dependency. Streaming is surfaced through the `on_token` callback.
"""

from __future__ import annotations

import json
import sqlite3
from typing import Any, Callable

from axiom.backends.base import LLMBackend
from axiom.edits import active_text
from axiom.events import EventSourcer
from axiom.prompts import DEFAULT_VERBOSITY_LEVEL
from axiom.logger import logger
from axiom.schema import get_connection
from axiom.kernel.patcher import patchable

REGENERATE_HOOK = "axiom.kernel:regenerate_step"


def history_to_messages(history: list[dict]) -> list[dict]:
    """Convert the event-sourced history (user_input / hero_intent / narrative_text) into LLM
    messages (the active variant is authoritative for the narrative).
    """
    messages: list[dict] = []
    for h in history:
        payload = h.get("payload", "")
        etype = h.get("event_type")
        if etype in ("user_input", "hero_intent"):
            text = payload.get("text", str(payload)) if isinstance(payload, dict) else str(payload)
            if etype == "hero_intent" and messages and messages[-1].get("role") == "user":
                messages[-1]["content"] = f"{messages[-1]['content']}\n[Hero] INTENT: {text}"
            else:
                messages.append({"role": "user", "content": text})
        elif etype == "narrative_text":
            messages.append({"role": "assistant", "content": active_text(payload)})
    return messages


@patchable("axiom.regenerate:regenerate_variant")
def regenerate_variant(
    llm: LLMBackend,
    db_path: str,
    save_id: str,
    turn_id: int,
    history: list[dict],
    system_prompt: str,
    user_message: str,
    temperature: float | None = None,
    top_p: float | None = None,
    min_p: float | None = None,
    dry_multiplier: float | None = None,
    verbosity_level: str = DEFAULT_VERBOSITY_LEVEL,
    player_id: str = "player_1",
    on_token: Callable[[str], None] | None = None,
    registry: Any | None = None,
    config: Any | None = None,
    mode: str | None = None,
) -> str:
    """Generate an alternative variant of turn `turn_id` and record it.

    The new variant is appended to the turn's `narrative_text` payload and
    becomes the **active** variant. Returns the generated text.
    `mode` is the game mode of the save (read from `Saves.difficulty` when None),
    so a Companion / Hardcore / Multiplayer turn is regenerated with its own prompt.
    """
    if registry is None:
        from axiom.kernel.registry import get_active_registry
        registry = get_active_registry()
        if registry is None:
            from axiom.kernel.loader import get_kernel_registry
            registry = get_kernel_registry()
    if not registry.has_hook(REGENERATE_HOOK):
        from axiom.kernel import NoTurnPipelineInstalledError
        raise NoTurnPipelineInstalledError(
            "The installed turn pipeline does not support regeneration (no active mod provides "
            f"'{REGENERATE_HOOK}')."
        )
    if config is None:
        from axiom.config import load_config
        config = load_config()

    from axiom.epoch import get_session_epoch_manager
    from axiom.turn_contract import TurnStepContext
    epoch_mgr = get_session_epoch_manager(save_id)
    captured_epoch = epoch_mgr.current

    samplers = {
        "temperature": temperature, "top_p": top_p, "min_p": min_p, "dry_multiplier": dry_multiplier,
    }
    # Who acted, as recorded by the turn: the companion is not the player.
    intents, hero_id = _turn_intents(db_path, save_id, turn_id)
    step_context = TurnStepContext(
        save_id=save_id,
        step=turn_id,
        input=user_message,
        db_path=db_path,
        epoch=captured_epoch,
        llm=llm,
        stream_token_callback=on_token,
        verbosity_level=verbosity_level,
        mode=mode or _read_save_mode(db_path, save_id),
        intents=intents or {player_id: user_message},
        hero_entity_id=hero_id,
        auto_commit=False,
        history=history_to_messages(history),
        system_prompt=system_prompt,
        config=config,
        **{name: value for name, value in samplers.items() if value is not None},
    )
    # Unguarded: LLM errors and cancellation reach the caller unchanged. One pipeline only
    # (one LLM call), and no patch changes while it writes (DOC §6.2.3).
    from axiom.kernel.patcher import step_patch_freeze
    with step_patch_freeze():
        registry.invoke_last_hook_unguarded(REGENERATE_HOOK, step_context)
    if step_context.result is None:
        raise RuntimeError(
            "The turn pipeline ran but produced no variant "
            "(see the mod statuses: `axiom mods list`)."
        )
    if not isinstance(step_context.result, str):
        raise TypeError(
            f"'{REGENERATE_HOOK}' must put the new text (str) in `result`, "
            f"got {type(step_context.result).__name__}."
        )
    narrative_text = step_context.result
    if not narrative_text.strip():
        # The current variant stays: an empty one would replace it on screen.
        raise RuntimeError("The AI returned no text for this variant. Try again.")

    with epoch_mgr.guarded_write(captured_epoch) as valid:
        if valid:
            append_variant(db_path, save_id, turn_id, narrative_text)
        else:
            logger.info(
                "Discarded regenerated variant for save %s turn %d (session epoch changed)",
                save_id,
                turn_id,
            )
    return narrative_text


def _turn_intents(db_path: str, save_id: str, turn_id: int) -> tuple[dict[str, str], str | None]:
    """({character: action}, id of the companion or None) of a turn already played."""
    intents: dict[str, str] = {}
    hero_id = None
    try:
        with get_connection(db_path) as conn:
            rows = conn.execute(
                "SELECT event_type, target_entity, payload FROM Event_Log WHERE save_id = ? AND turn_id = ? "
                "AND event_type IN ('user_input', 'hero_intent') ORDER BY event_id;",
                (save_id, turn_id),
            ).fetchall()
    except sqlite3.Error:
        return {}, None
    for event_type, entity_id, raw in rows:
        payload = json.loads(raw)
        intents[entity_id] = str(payload.get("text", "")) if isinstance(payload, dict) else str(payload)
        if event_type == "hero_intent":
            hero_id = entity_id
    return intents, hero_id


def _read_save_mode(db_path: str, save_id: str) -> str:
    """Game mode of a save (`Saves.difficulty`), "Normal" if unknown."""
    try:
        with get_connection(db_path) as conn:
            row = conn.execute(
                "SELECT difficulty FROM Saves WHERE save_id = ?;", (save_id,)
            ).fetchone()
        if row and row[0]:
            return str(row[0])
    except sqlite3.Error:
        logger.debug("Could not read the save mode for regenerate", exc_info=True)
    return "Normal"


def append_variant(db_path: str, save_id: str, turn_id: int, text: str) -> bool:
    """Append `text` as the active variant of a turn's `narrative_text`.

    A historical non-multiverse payload is converted on the way. Returns False
    when the turn has no narrative event (nothing is written).
    """
    with get_connection(db_path) as conn:
        row = conn.execute(
            "SELECT payload FROM Event_Log WHERE save_id = ? AND turn_id = ? "
            "AND event_type = 'narrative_text';",
            (save_id, turn_id),
        ).fetchone()
        if not row:
            return False

    payload = json.loads(row[0])
    if not isinstance(payload, dict) or "variants" not in payload:
        old = payload.get("text", "") if isinstance(payload, dict) else str(payload)
        payload = {"active": 0, "variants": [old]}

    payload["variants"].append(text)
    payload["active"] = len(payload["variants"]) - 1
    return EventSourcer(db_path).update_event_payload(save_id, turn_id, "narrative_text", payload)
