"""mods/axiom.time/main.py

Official mod: axiom.time (Diegetic Time System, Calendar & Off-Screen Chronicler)

All of the in-game time of a turn lives here; without this mod no time passes:
1. `axiom.step:gather_context`: time of day and scheduled events due now (injected
   in the narration prompt by the turn).
2. Output field `elapsed_minutes` (sub-schema + instruction contributed to the
   turn's JSON block) and, at `axiom.step:response_parsed`, the fallback when the
   narrator did not say: the Timekeeper (time model), then a default per scene pace.
3. `axiom.step:after_step`: Timeline row and fired scheduled events staged in the
   turn's write batch; the Chronicler (off-screen simulation) after the commit.
4. Service "time" for the UIs (formatting with the universe calendar).
"""

from __future__ import annotations

import json
import re
from typing import Any

from axiom.kernel.context import ModContext
from axiom.logger import logger
from axiom.options import SLOT as OPTIONS, option_value
from axiom.shortcuts import JUMP_HOURS, shortcut_of
from mods.axiom.time.time_prompts import build_timekeeper_prompt
from mods.axiom.time.time_system import CalendarConfig, TimeSystem, get_time_of_day_context

#: Minutes of a turn when neither the narrator nor the Timekeeper said (per scene pace).
PACE_DEFAULT_MINUTES = {
    "combat": 2,
    "dialogue": 5,
    "conversation": 5,
    "exploration": 15,
    "travel": 60,
    "deliberate": 15,
    "montage": 60,
    "tension": 10,
}


class TimeService:
    """Public service exposed by axiom.time to the engine and UIs."""

    @staticmethod
    def timeline(db_path: str, save_id: str) -> list[dict[str, Any]]:
        """Rows of the timeline (turn_id, in_game_time, description), newest first."""
        from axiom.schema import get_connection

        with get_connection(db_path) as conn:
            return [dict(r) for r in conn.execute(
                "SELECT turn_id, in_game_time, description FROM Timeline "
                "WHERE save_id = ? ORDER BY turn_id DESC;", (save_id,))]

    @staticmethod
    def get_calendar(db_path: str) -> CalendarConfig:
        from axiom.schema import get_connection
        with get_connection(db_path) as conn:
            row = conn.execute("SELECT value FROM Universe_Meta WHERE key = 'calendar_config';").fetchone()
        return CalendarConfig.from_json(row[0] if row and row[0] else "{}")

    @classmethod
    def time_system(cls, db_path: str) -> TimeSystem:
        return TimeSystem(cls.get_calendar(db_path))

    @staticmethod
    def time_system_from_meta(calendar_json: str | None) -> TimeSystem:
        """TimeSystem of a universe from its stored calendar (Universe_Meta['calendar_config'])."""
        return TimeSystem(CalendarConfig.from_json(calendar_json or "{}"))

    @classmethod
    def format_time(cls, db_path: str, minute: int) -> str:
        try:
            return cls.time_system(db_path).get_time_string(minute)
        except Exception:
            logger.exception("[axiom.time] Could not format minute %s", minute)
            return str(minute)

    @staticmethod
    def get_current_time(db_path: str, save_id: str) -> int:
        from axiom.db_helpers import get_current_time
        return get_current_time(db_path, save_id)

    @staticmethod
    def time_of_day(minute: int) -> str:
        return get_time_of_day_context(minute)


# ---------------------------------------------------------------------------
# Turn
# ---------------------------------------------------------------------------

def on_gather_context(ctx: Any) -> None:
    """Time of day and the scheduled events due now (narrated this turn, fired with it)."""
    db_path = getattr(ctx, "db_path", "")
    if db_path:
        try:
            ctx.time_ctx = TimeService.format_time(db_path, ctx.total_mins)
        except Exception:
            ctx.time_ctx = get_time_of_day_context(ctx.total_mins)
    else:
        ctx.time_ctx = get_time_of_day_context(ctx.total_mins)
    ctx.triggered_events = []
    if not db_path:
        return
    from axiom.schema import get_connection
    with get_connection(db_path) as conn:
        rows = conn.execute(
            """
            SELECT e.event_id, e.title, e.description
            FROM Scheduled_Events e
            LEFT JOIN Fired_Scheduled_Events f ON e.event_id = f.event_id AND f.save_id = ?
            WHERE e.trigger_minute <= ? AND f.event_id IS NULL;
            """,
            (ctx.save_id, ctx.total_mins),
        ).fetchall()
    ctx.triggered_events = [dict(r) for r in rows]


MOST_MINUTES = 1000 * 525_600  # a thousand years in one turn


def on_time_elapsed(val: Any, ctx: Any) -> None:
    """Output field `elapsed_minutes`: the narrator's own estimate."""
    try:
        mins = min(MOST_MINUTES, max(0, int(val)))
    except (ValueError, TypeError, OverflowError):
        return
    ctx.elapsed_minutes = mins
    ctx.new_time = ctx.total_mins + mins
    ctx.time_from_narrator = True


def _ask_timekeeper(ctx: Any) -> int | None:
    llm = getattr(ctx, "time_llm", None) or getattr(ctx, "llm", None)
    if llm is None:
        return None
    prompt = build_timekeeper_prompt(ctx.combined_intents_text, ctx.narrative_text)
    try:
        stop_seqs = ["<|eot_id|>", "<|im_end|>", "</s>"]
        resp = llm.complete(prompt, max_tokens=150, temperature=0.1, stop_sequences=stop_seqs)
    except Exception as err:
        from axiom.backends.base import GenerationCancelled
        if isinstance(err, GenerationCancelled):
            raise
        logger.error("[axiom.time] Timekeeper failed: %s", err)
        return None
    data = getattr(resp, "tool_call", None) or {}
    if not data:
        raw_text = getattr(resp, "narrative_text", str(resp)) or ""
        match = re.search(r"\{.*?\}", raw_text, re.DOTALL)
        if match:
            try:
                data = json.loads(match.group(0))
            except json.JSONDecodeError:
                data = {}
        if not data and "{" in raw_text:
            brace_idx = raw_text.find("{")
            candidate = raw_text[brace_idx:].strip()
            if not candidate.endswith("}"):
                candidate = candidate + "}"
            try:
                data = json.loads(candidate)
            except json.JSONDecodeError:
                pass
        if not data:
            m = re.search(r'"elapsed_minutes"\s*:\s*(\d+)', raw_text)
            if m:
                data = {"elapsed_minutes": int(m.group(1))}
    try:
        return int(data["elapsed_minutes"]) if isinstance(data, dict) and "elapsed_minutes" in data else None
    except (TypeError, ValueError):
        return None


#: From this many minutes on, a turn is a jump (sleep, journey, days of waiting).
JUMP_MINUTES = 120


def on_clock(val: Any, ctx: Any) -> None:
    """Output field `clock`: the time of day the story reached after a jump."""
    match = re.fullmatch(r"\s*(\d{1,2})\s*[:hH]\s*(\d{2})\s*", str(val or ""))
    ctx.told_clock = (int(match[1]), int(match[2])) if match else None


def _follow_told_clock(ctx: Any) -> None:
    """A night's sleep is "720 minutes" for the narrator whatever the hour it starts at: the
    story said it is morning, the clock would say evening for the rest of the game."""
    told = getattr(ctx, "told_clock", None)
    if not told or not getattr(ctx, "db_path", ""):
        return
    system = TimeService.time_system(ctx.db_path)
    if told[0] < system.config.hours_per_day and told[1] < system.config.minutes_per_hour:
        until = system.minutes_until_clock(ctx.total_mins, ctx.elapsed_minutes, *told)
        if ctx.elapsed_minutes < JUMP_MINUTES and not JUMP_MINUTES <= until <= 16 * 60:
            return  # no jump: the count of minutes is right, the clock is a copy of the old one
        ctx.elapsed_minutes = until
        ctx.new_time = ctx.total_mins + ctx.elapsed_minutes


def _jump(ctx: Any) -> bool:
    """The player asked for the evening or the next morning: exactly there."""
    hour = JUMP_HOURS.get(shortcut_of(getattr(ctx, "combined_intents_text", "")) or "")
    if hour is None or not getattr(ctx, "db_path", ""):
        return False
    ctx.elapsed_minutes = _minutes_until(ctx, hour)
    ctx.new_time = ctx.total_mins + ctx.elapsed_minutes
    return True


def _minutes_until(ctx: Any, hour: int) -> int:
    """Minutes until this hour (of a day of 24 hours), a whole day when it is now."""
    system = TimeService.time_system(ctx.db_path)
    clock, day = system.get_time_components(ctx.total_mins), system.config.minutes_per_day
    return (day * hour // 24 - clock.hour * system.config.minutes_per_hour - clock.minute) % day or day


def on_response_parsed(ctx: Any) -> None:
    if _jump(ctx):
        return
    _find_elapsed(ctx)
    _follow_told_clock(ctx)


def _find_elapsed(ctx: Any) -> None:
    """The narrator gave no time: ask the Timekeeper, else use the scene pace default."""
    if getattr(ctx, "time_from_narrator", False):
        return
    legacy = (getattr(ctx, "parsed_tool_call", None) or {}).get("time_elapsed_minutes")
    if legacy is not None:  # key asked by older prompts; read, not requested anymore
        on_time_elapsed(legacy, ctx)
        if getattr(ctx, "time_from_narrator", False):
            return
    from axiom.config import load_config
    elapsed = _ask_timekeeper(ctx) if load_config().timekeeper_enabled else None
    if elapsed is None:
        elapsed = PACE_DEFAULT_MINUTES.get(ctx.scene_pace, 15)
    ctx.elapsed_minutes = max(0, elapsed)
    ctx.new_time = ctx.total_mins + ctx.elapsed_minutes


def on_after_step(ctx: Any) -> None:
    """Timeline row, fired scheduled events (staged with the turn), Chronicler."""
    description = getattr(ctx, "travel_note", None) or f"Turn advanced by {ctx.elapsed_minutes} mins"
    new_time = ctx.new_time
    fired = [str(ev["event_id"]) for ev in getattr(ctx, "triggered_events", []) or []]

    def write(conn: Any, save_id: str, turn_id: int) -> None:
        conn.execute(
            "INSERT INTO Timeline (save_id, turn_id, in_game_time, description) VALUES (?, ?, ?, ?);",
            (save_id, turn_id, new_time, description),
        )
        if fired:
            from mods.axiom.time.tables import ensure_fired_events_table
            ensure_fired_events_table(conn)
            conn.executemany(
                "INSERT OR IGNORE INTO Fired_Scheduled_Events (save_id, event_id, fired_turn_id) "
                "VALUES (?, ?, ?);",
                [(save_id, eid, turn_id) for eid in fired],
            )

    ctx.write_batch.stage_op(write)

    # Off-screen world simulation, after the commit.
    db_path = getattr(ctx, "db_path", "")
    if not db_path:
        return
    from axiom.config import load_config
    from axiom.events import EventSourcer
    from mods.axiom.time.chronicler import ChroniclerEngine, _DEFAULT_TRIGGER_INTERVAL

    chronicler = ChroniclerEngine(
        llm=getattr(ctx, "llm", None),
        event_sourcer=EventSourcer(db_path),
        db_path=db_path,
        trigger_interval=getattr(load_config(), "chronicler_minutes_interval", _DEFAULT_TRIGGER_INTERVAL),
    )
    if option_value("axiom.time:chronicler", True) and chronicler.should_trigger(ctx.new_time, ctx.total_mins):
        save_id, turn_id = ctx.save_id, ctx.turn_id
        captured_epoch = getattr(ctx, "epoch", None)
        epoch_checker = getattr(ctx, "epoch_checker", None)
        ctx.write_batch.post_commit_callbacks.append(
            lambda: chronicler.run(
                save_id,
                turn_id,
                epoch=captured_epoch,
                epoch_checker=epoch_checker,
            )
        )


def _just_jumped(ctx: Any) -> int:
    """Minutes that the turn before lasted (a night, a journey)."""
    from axiom.schema import get_connection
    with get_connection(ctx.db_path) as conn:
        last = conn.execute(
            "SELECT in_game_time FROM Timeline WHERE save_id = ? AND turn_id < ? AND description NOT LIKE ? "
            "GROUP BY turn_id ORDER BY turn_id DESC LIMIT 2;", (ctx.save_id, ctx.turn_id, NEWS_MARK + "%")).fetchall()
    return max(0, int(last[0][0]) - int(last[1][0])) if len(last) > 1 else 0  # one alone: an imported game


def hour_note(ctx: Any) -> dict[str, Any] | None:
    """The hour, next to the player's action: said only far above, narrators tell a morning at 17:00."""
    now = getattr(ctx, "time_ctx", "")
    if not now or not getattr(ctx, "db_path", ""):
        return None
    night = _minutes_until(ctx, JUMP_HOURS["morning"])
    hours = _just_jumped(ctx) // 60
    gone = (
        f" About {hours} hours went by just before this action: a ship about to leave has left, an appointment or a deadline of "
        "before is past, those who were in a hurry are elsewhere. Do not play those scenes again as if no time had passed."
    ) if hours >= 4 else ""
    return {"position": "user", "check": True, "text": (
        f"(It is now {now}: the light and what people do fit this hour, whatever earlier answers said.{gone} "
        f"If the player sleeps until morning, elapsed_minutes is {night}. If the action says how long it lasts and the story lets "
        "it happen (\"I sleep two hours\", \"I watch for ten minutes\"), elapsed_minutes is that length.)"
    )}


ELAPSED_FIELD = {
    "name": "elapsed_minutes",
    "schema": 5,
    "instruction": (
        "Give the in-game minutes this turn took (integer: a short exchange 1-5, "
        "an action scene 10-30, a journey 60+)."
    ),
    "handler": on_time_elapsed,
    "check": True,
}


CLOCK_FIELD = {
    "name": "clock",
    "schema": "",
    "instruction": (
        "Only when this answer jumps in time (a night's sleep, a long journey, days of waiting): the time of day at "
        "its LAST line, as HH:MM on 24 hours (waking at dawn: \"06:30\"). Else leave it empty."
    ),
    "handler": on_clock,
    "check": True,
}

NEWS_MARK = "[WORLD NEWS] "


def _ago(minutes: int, per_hour: int, per_day: int) -> str:
    if minutes >= per_day:
        return f"{minutes // per_day} days ago" if minutes >= 2 * per_day else "yesterday"
    return f"{max(1, minutes // per_hour)} h ago"


def world_news_section(ctx: Any) -> dict[str, Any] | None:
    """What the Chronicler decided, and what the author planned: without it the narrator invents
    other news, and tells the planned events before their time."""
    db_path = getattr(ctx, "db_path", "")
    if not db_path:
        return None
    from axiom.schema import get_connection
    with get_connection(db_path) as conn:
        now = ctx.total_mins or 0
        news = conn.execute(
            "SELECT in_game_time, description FROM Timeline WHERE save_id = ? AND turn_id < ? AND description LIKE ? "
            "ORDER BY event_id DESC LIMIT 6;", (ctx.save_id, ctx.turn_id, NEWS_MARK + "%")).fetchall()
        coming = conn.execute(
            "SELECT title, trigger_minute FROM Scheduled_Events WHERE trigger_minute > ? "
            "ORDER BY trigger_minute LIMIT 3;", (now,)).fetchall()
        fired = conn.execute(
            "SELECT e.title, e.description FROM Fired_Scheduled_Events f JOIN Scheduled_Events e "
            "ON e.event_id = f.event_id WHERE f.save_id = ? AND f.fired_turn_id < ? "
            "ORDER BY f.fired_turn_id DESC LIMIT 3;", (ctx.save_id, ctx.turn_id)).fetchall()
    cfg = TimeService.get_calendar(db_path)
    lines = []
    if fired:
        lines.append("ALREADY HAPPENED (a fact, whatever was told before; do not make it happen again):")
        lines += [f"- {title}: {text}" for title, text in reversed(fired)]
    if news:
        lines.append(
            "WORLD NEWS (true in this world; rumours, newspapers and informed people may speak of it when it fits. "
            "Never contradict it, never list it):")
        lines += [f"- {_ago(max(0, now - t), cfg.minutes_per_hour, cfg.minutes_per_day)}: {d[len(NEWS_MARK):]}"
                  for t, d in reversed(news)]
    if coming:
        lines.append(
            "PLANNED, NOT HAPPENED YET (the game tells you when it does; until then characters may fear or expect "
            "it, but it must NOT happen in the story, not even as a rumour said true):")
        lines += [f"- {title} (in {max(1, (t - now) // cfg.minutes_per_day)} days)" for title, t in coming]
    return {"position": "system", "depth": 0, "text": "\n".join(lines)} if lines else None


def init(ctx: ModContext) -> None:
    """Mod entry point."""
    ctx.contribute_slot("axiom.turn:output_fields", CLOCK_FIELD)
    ctx.contribute_slot("axiom.turn:prompt_sections", world_news_section)
    ctx.register_service("time", TimeService())
    ctx.contribute_slot(OPTIONS, {
        "name": "chronicler", "title": "The world lives away from the player", "saves": ["requests"], "normal": True,
        "light": False, "loses": "Nothing happens any more where the player is not, except the planned events.",
    })
    ctx.contribute_slot("axiom.turn:output_fields", ELAPSED_FIELD)
    ctx.contribute_slot("axiom.turn:prompt_sections", hour_note)
    ctx.register_hook("axiom.step:gather_context", on_gather_context)
    ctx.register_hook("axiom.step:response_parsed", on_response_parsed)
    ctx.register_hook("axiom.step:after_step", on_after_step)

    # Contribute sidebar widget to axiom.ui.qt
    try:
        from mods.axiom.time.ui.timeline_view import TimelineView
        ctx.contribute_slot("axiom.ui.qt:sidebar_widget", TimelineView)
    except ImportError as exc:
        logger.debug("[axiom.time] Qt timeline view unavailable: %s", exc)
