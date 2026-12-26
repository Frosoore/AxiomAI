"""community.survival - hunger, thirst and fatigue.

The engine keeps three clocks: time since the last meal, since the last drink, and time
awake. The narrator only says what happened in its reply (ate, drank, hours slept, hard
effort); the clocks, the thresholds and what the player is told are worked out here.
"""

from __future__ import annotations

from typing import Any

from axiom.kernel.context import ModContext

#: need -> minutes after which level 1, 2, 3 is reached.
_LIMITS = {
    "food": (8 * 60, 24 * 60, 48 * 60),
    "water": (8 * 60, 16 * 60, 30 * 60),
    "awake": (16 * 60, 22 * 60, 32 * 60),
}
#: What the narrator is told at each level.
_WORDS = {
    "food": ("not hungry", "hungry", "very hungry, weakened", "starving, barely able to act"),
    "water": ("not thirsty", "thirsty", "very thirsty, headache and weakness", "dangerously dehydrated"),
    "awake": ("rested", "tired", "exhausted, clumsy and slow", "about to collapse from lack of sleep"),
}
_ICONS = {"food": "🍖", "water": "💧", "awake": "😴"}
#: Without the time mod, a turn counts as this many minutes.
_MINUTES_PER_TURN = 30
_NEW_BODY = {"food": 0, "water": 0, "awake": 0}


def keep_body(state: dict[str, int], event: dict[str, Any]) -> dict[str, int]:
    """Reducer: each ``body`` event holds the clocks after its turn."""
    if event["type"] != "body":
        return state
    return {need: int(event["payload"].get(need, 0)) for need in _NEW_BODY}


def level(need: str, minutes: int) -> int:
    """0 (fine) to 3 (critical)."""
    return sum(minutes >= limit for limit in _LIMITS[need])


def next_body(body: dict[str, int], elapsed: int, report: dict[str, Any]) -> dict[str, int]:
    """The clocks after a turn of ``elapsed`` minutes in which ``report`` happened."""
    try:
        slept = max(0.0, min(24.0, float(report.get("hours_slept") or 0))) * 60
    except (TypeError, ValueError):
        slept = 0.0
    slept = int(min(slept, max(elapsed, slept)))
    up = max(0, elapsed - slept)
    hungry = up + slept // 2  # a sleeping body asks for less
    if report.get("hard_effort") is True:
        hungry += up // 2
    food = 0 if report.get("ate") is True else body["food"] + hungry
    water = 0 if report.get("drank") is True else body["water"] + hungry
    if slept >= 6 * 60:
        awake = up
    else:
        awake = max(0, body["awake"] - 2 * slept) + up
        if report.get("hard_effort") is True:
            awake += up // 2
    return {"food": food, "water": water, "awake": awake}


def build_survival_prompt_section(body: dict[str, int]) -> dict[str, Any]:
    """Slot handler for axiom.turn:prompt_sections: the body of the player, next to their action."""
    now = ", ".join(_WORDS[need][level(need, body[need])] for need in _NEW_BODY)
    return {
        "position": "post_history",
        "text": (
            "SURVIVAL (rules of this game): the player character must eat, drink and sleep.\n"
            f"Their body right now: {now}.\n"
            "Show it in the story when it matters: a need that is not met weighs on what they try to do, "
            "and a severe one can make it fail. Give food, water and places to sleep a real place in the "
            "world. Never make the player eat, drink or sleep unless their action says so."
        ),
    }


SURVIVAL_FIELD_INSTRUCTION = (
    "What the player character did during the time this reply covers: ate (a meal or real food, not just "
    "picking it up), drank (any drink, including with a meal), hours_slept (0 if they did not sleep; resting "
    "awake is not sleep), hard_effort (running, fighting, climbing, carrying, a forced march)."
)


def _text(key: str, default: str) -> str:
    try:
        from core.localization import tr
    except ImportError:  # the engine used without the app
        return default
    return tr(key, default=default)


def warnings(before: dict[str, int], after: dict[str, int]) -> list[str]:
    """One line for the player for each need that just got worse."""
    return [
        f"{_ICONS[need]} " + _text(f"survival_{need}_{level(need, after[need])}", _WORDS[need][level(need, after[need])])
        for need in _NEW_BODY
        if level(need, after[need]) > level(need, before[need])
    ]


def render_panel(body: dict[str, int]) -> str:
    """Plain text of the side panel: one gauge per need."""
    lines = []
    for need in _NEW_BODY:
        worst = level(need, body[need])
        label = _text(f"survival_{need}", need.capitalize())
        word = _text(f"survival_{need}_{worst}", _WORDS[need][worst])
        lines.append(f"{_ICONS[need]} {label}  {'●' * (3 - worst)}{'○' * worst}  {word}")
    return "\n".join(lines)


def init(ctx: ModContext) -> None:
    """Initialize the mod and register its hooks and slot contributions."""
    ctx.journal.register_reducer("body", keep_body, dict(_NEW_BODY))

    def on_report(value: Any, turn_ctx: Any) -> None:
        turn_ctx.survival_report = value if isinstance(value, dict) else {}

    def on_response_parsed(turn_ctx: Any) -> None:
        """Move the clocks by the turn's time, and tell the player what got worse."""
        if getattr(turn_ctx, "write_batch", None) is None:
            return
        elapsed = int(getattr(turn_ctx, "elapsed_minutes", 0) or 0)
        if not ctx.is_mod_active("axiom.time"):
            elapsed = _MINUTES_PER_TURN
        before = ctx.journal.state(turn_ctx, "body")
        after = next_body(before, elapsed, getattr(turn_ctx, "survival_report", None) or {})
        ctx.journal.emit(turn_ctx, "body", after, target=getattr(turn_ctx, "player_entity_id", "player"))
        turn_ctx.narrative_text = tell(getattr(turn_ctx, "narrative_text", ""), before, after)

    def tell(text: str, before: dict[str, int], after: dict[str, int]) -> str:
        told = warnings(before, after)
        return f"{text.rstrip()}\n\n*{' · '.join(told)}*" if told and text else text

    def tell_again(text: str, turn_ctx: Any) -> str:
        """Another version of an old turn: the warnings of that turn, read and not counted again."""
        if not getattr(turn_ctx, "is_regeneration", False):
            return text  # the time of the turn is not known yet: see on_response_parsed
        before, after = (ctx.journal.state_at(turn_ctx.db_path, turn_ctx.save_id, "body", at_step=step)
                         for step in (turn_ctx.turn_id - 1, turn_ctx.turn_id))
        return tell(text, before, after)

    ctx.contribute_slot(
        "axiom.turn:prompt_sections",
        lambda turn_ctx: build_survival_prompt_section(ctx.journal.state(turn_ctx, "body")),
    )
    ctx.contribute_slot("axiom.turn:output_fields", {
        "name": "survival",
        "schema": {"ate": False, "drank": False, "hours_slept": 0, "hard_effort": False},
        "instruction": SURVIVAL_FIELD_INSTRUCTION,
        "handler": on_report,
    })
    ctx.contribute_slot("axiom.turn:final_text_filter", tell_again)
    ctx.contribute_slot("axiom.ui.web:side_panel", {
        "id": "community.survival.body",
        "title": lambda: "🏕️ " + _text("survival_title", "Survival"),
        "render": lambda session: render_panel(
            ctx.journal.state_at(session.db_path, session.save_id, "body")
        ),
    })
    ctx.register_hook("axiom.step:response_parsed", on_response_parsed)
