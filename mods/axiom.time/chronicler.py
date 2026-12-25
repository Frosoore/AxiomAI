"""
mods/axiom.time/chronicler.py

The Chronicler Engine — Axiom AI's macro-simulation agent.

The Chronicler simulates the independent evolution of the off-screen world
(factions, VIP NPCs, cities) without the player's involvement.  It runs
periodically (every N player turns, or on explicit time-skip events) and
produces JSON tool calls that update entity stats in the database.

Design principles
-----------------
- The Chronicler NEVER raises on malformed LLM responses.  A broken world
  simulation is always preferable to a crashed game session.
- All updates are written to Event_Log with event_type='chronicler_update'
  so they are included in checkpoint replays and can be rewound.
- World_Tension_Level (stored in Universe_Meta) throttles the severity of
  simulated events: low tension → mundane shifts, high tension → cataclysms.
"""

import json
import sqlite3
from dataclasses import dataclass, field
from typing import Any

from axiom.logger import logger
from axiom.events import EventSourcer
from axiom.schema import get_connection
from axiom.backends.base import LLMBackend, LLMMessage
from mods.axiom.time.time_prompts import build_chronicler_prompt


_DEFAULT_TENSION: float = 0.3
# In-game minutes between Chronicler runs (the world clock, not player turns).
_DEFAULT_TRIGGER_INTERVAL: int = 720

# Entity types tracked by the Chronicler (player is excluded)
_CHRONICLER_ENTITY_TYPES: tuple[str, ...] = ("npc", "faction", "world")


# ---------------------------------------------------------------------------
# Result type
# ---------------------------------------------------------------------------

@dataclass
class ChroniclerResult:
    """The complete output of one Chronicler world-simulation run.

    Attributes:
        updated_entities:   entity_ids whose stats were changed.
        events_appended:    Count of new Event_Log entries written.
        world_tension_used: The World_Tension_Level active during this run.
        world_news:         A list of major off-screen event descriptions.
    """
    updated_entities: list[str] = field(default_factory=list)
    events_appended: int = 0
    world_tension_used: float = _DEFAULT_TENSION
    world_news: list[str] = field(default_factory=list)


# ---------------------------------------------------------------------------
# ChroniclerEngine
# ---------------------------------------------------------------------------

class ChroniclerEngine:
    """Simulates the off-screen world by calling the LLM periodically.

    Args:
        llm:              The LLM backend used for world simulation calls.
        event_sourcer:    Handles Event_Log writes and State_Cache reads.
        db_path:          Path to the universe .db for entity and meta queries.
        trigger_interval: In-game minutes between automatic Chronicler runs.
                          Defaults to 720 (12 in-game hours).
    """

    def __init__(
        self,
        llm: LLMBackend,
        event_sourcer: EventSourcer,
        db_path: str,
        trigger_interval: int = _DEFAULT_TRIGGER_INTERVAL,
    ) -> None:
        self._llm = llm
        self._event_sourcer = event_sourcer
        self._db_path = db_path
        self._trigger_interval = trigger_interval

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def should_trigger(
        self,
        current_time: int,
        previous_time: int,
    ) -> bool:
        """Return True if the in-game clock crossed a trigger_interval boundary.

        The Chronicler is driven by in-game minutes, not player turns: it fires
        once whenever the world clock moves from one `trigger_interval`-minute
        block into a later one. This makes a single long time-skip trigger
        exactly one off-screen simulation, while many short turns accumulate
        until they cross the next boundary (Pilier 5 / TICKET-018).

        Pure function — no I/O.

        Args:
            current_time:  The world clock (in-game minutes) after this turn.
            previous_time: The world clock before this turn's time advance.

        Returns:
            True when `previous_time` and `current_time` fall in different
            `trigger_interval`-minute blocks (i.e. a boundary was crossed).
        """
        if self._trigger_interval <= 0:
            return False
        if current_time <= previous_time:
            return False
        return (current_time // self._trigger_interval) > (previous_time // self._trigger_interval)

    def run(
        self,
        save_id: str,
        turn_id: int,
        temperature: float = 0.7,
        top_p: float = 1.0,
        *,
        epoch: int | None = None,
        epoch_checker: Any = None,
    ) -> ChroniclerResult:
        """Execute one Chronicler world-simulation cycle.

        Steps:
          1. Read World_Tension_Level from Universe_Meta.
          2. Fetch all active off-screen entities and their current stats.
          3. Build the Chronicler prompt.
          4. Call the LLM (non-streaming; expects only a JSON tool call).
          5. Parse the resulting state_changes.
          6. Validate each change (entity must exist and be active).
          7. Persist valid changes via EventSourcer.
          8. Return ChroniclerResult.

        On any malformed LLM response the method logs a warning internally
        and returns an empty ChroniclerResult — it never raises.

        Args:
            save_id:     The save that owns the entities being simulated.
            turn_id:     The current turn number (used for Event_Log turn_id).
            temperature: Sampling temperature (0.0 to 1.0).
            top_p:       Nucleus sampling parameter (0.0 to 1.0).

        Returns:
            ChroniclerResult summarising what changed.
        """
        # Step 1 — World tension
        tension = self._fetch_world_tension()

        # Step 2 — Off-screen entities
        off_screen = self._fetch_off_screen_entities(save_id)
        if not off_screen:
            return ChroniclerResult(world_tension_used=tension)

        # Step 3 — Build prompt
        messages = build_chronicler_prompt(off_screen, tension, self._context(save_id, turn_id))

        # Step 4 — Call LLM
        if epoch is not None and epoch_checker is not None:
            try:
                if epoch_checker() != epoch:
                    return ChroniclerResult(world_tension_used=tension)
            except Exception:
                return ChroniclerResult(world_tension_used=tension)
        try:
            llm_response = self._llm.complete(
                messages, temperature=temperature, top_p=top_p, max_tokens=4000
            )
        except Exception:
            # Connection / parse errors must not crash world simulation
            return ChroniclerResult(world_tension_used=tension)

        # Step 5 — Parse state_changes
        if llm_response.tool_call is None:
            return ChroniclerResult(world_tension_used=tension)

        try:
            state_changes: list[dict[str, Any]] = (
                llm_response.tool_call.get("state_changes", [])
            )
            world_news: list[str] = (
                llm_response.tool_call.get("world_news", [])
            )
        except (AttributeError, TypeError):
            return ChroniclerResult(world_tension_used=tension)

        if not isinstance(state_changes, list):
            state_changes = []
        if not isinstance(world_news, list):
            world_news = []

        # Step 6 + 7 — Validate and persist state changes atomically under epoch guard
        valid_entity_ids = {e["entity_id"] for e in off_screen}
        from axiom.db_helpers import load_defined_stat_names
        known_stats = {"location", "description", *(n.lower() for n in load_defined_stat_names(self._db_path))}
        known_stats |= {key.lower() for e in off_screen for key in e.get("stats", {})}
        updated_entities: list[str] = []
        staged_events: list[tuple[str, int, str, str, dict[str, Any]]] = []

        for change in state_changes:
            if not isinstance(change, dict):
                continue

            entity_id: str = str(change.get("entity_id", ""))
            stat_key: str = str(change.get("stat_key", ""))
            delta = change.get("delta")
            value = change.get("value")

            if not entity_id or entity_id not in valid_entity_ids:
                continue  # silently skip unknown entities
            if stat_key.lower() not in known_stats:
                continue  # an invented stat

            use_value = value is not None and (
                delta is None or (delta == 0 and str(value).strip() != "")
            )
            if not use_value and delta is not None:
                try:
                    delta_f = float(delta)
                except (TypeError, ValueError):
                    if value is not None and str(value).strip() != "":
                        payload = {
                            "entity_id": entity_id,
                            "stat_key": stat_key,
                            "value": str(value),
                        }
                    else:
                        continue
                else:
                    payload = {
                        "entity_id": entity_id,
                        "stat_key": stat_key,
                        "delta": delta_f,
                    }
            elif value is not None:
                payload = {
                    "entity_id": entity_id,
                    "stat_key": stat_key,
                    "value": str(value),
                }
            else:
                continue  # no delta or value — skip

            staged_events.append((save_id, turn_id, "chronicler_update", entity_id, payload))
            if entity_id not in updated_entities:
                updated_entities.append(entity_id)

        def _commit_chronicler_writes() -> int:
            if epoch is not None and epoch_checker is not None:
                try:
                    if epoch_checker() != epoch:
                        return -1
                except Exception:
                    return -1
            from axiom.db_helpers import get_current_time
            current_minute = get_current_time(self._db_path, save_id)
            written = 0
            with get_connection(self._db_path) as conn:
                if staged_events:
                    conn.executemany(
                        "INSERT INTO Event_Log (save_id, turn_id, event_type, target_entity, payload) "
                        "VALUES (?, ?, ?, ?, ?);",
                        [
                            (sid, tid, etype, tgt, json.dumps(pl, ensure_ascii=False))
                            for sid, tid, etype, tgt, pl in staged_events
                        ],
                    )
                    written = len(staged_events)
                for news_item in world_news:
                    conn.execute(
                        "INSERT INTO Timeline (save_id, turn_id, in_game_time, description) VALUES (?, ?, ?, ?);",
                        (save_id, turn_id, current_minute, f"[WORLD NEWS] {news_item}"),
                    )
                conn.commit()
            if staged_events:
                try:
                    self._event_sourcer.update_state_cache(save_id, staged_events)
                except Exception as exc:
                    logger.warning("[CHRONICLER] Failed to update State_Cache: %s", exc)
            return written

        events_appended = 0
        if epoch is not None:
            from axiom.epoch import get_session_epoch_manager
            mgr = get_session_epoch_manager(save_id)
            with mgr.guarded_write(epoch, epoch_checker) as ok:
                if not ok:
                    return ChroniclerResult(world_tension_used=tension)
                res_written = _commit_chronicler_writes()
                if res_written < 0:
                    return ChroniclerResult(world_tension_used=tension)
                events_appended = res_written
        else:
            events_appended = max(0, _commit_chronicler_writes())

        return ChroniclerResult(
            updated_entities=updated_entities,
            events_appended=events_appended,
            world_tension_used=tension,
            world_news=world_news
        )

    def force_trigger(self, save_id: str, turn_id: int) -> ChroniclerResult:
        """Explicitly trigger a Chronicler run regardless of turn threshold.

        Intended for time-skip actions (sleeping, fast travel) where the
        player has explicitly advanced time.  Semantically equivalent to run()
        but named distinctly for call-site clarity.

        Args:
            save_id:  The active save.
            turn_id:  The current turn number.

        Returns:
            ChroniclerResult from the simulation run.
        """
        return self.run(save_id, turn_id)

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _context(self, save_id: str, turn_id: int) -> str:
        """How long the world was left alone, what it already did, what must not happen yet, and
        the player's language (the news are shown as they are)."""
        from axiom.config import load_config
        from axiom.db_helpers import get_current_time
        from axiom.textfmt import guess_language
        now = get_current_time(self._db_path, save_id)
        lines = []
        try:
            with get_connection(self._db_path) as conn:
                old = conn.execute(
                    "SELECT in_game_time, description FROM Timeline WHERE save_id = ? AND description LIKE "
                    "'[WORLD NEWS]%' ORDER BY event_id DESC LIMIT 9;", (save_id,)).fetchall()
                coming = [r[0] for r in conn.execute(
                    "SELECT title FROM Scheduled_Events WHERE trigger_minute > ? ORDER BY trigger_minute LIMIT 5;",
                    (now,))]
                said = [json.loads(r[0]).get("text", "") for r in conn.execute(
                    "SELECT payload FROM Event_Log WHERE save_id = ? AND event_type = 'user_input' "
                    "ORDER BY event_id DESC LIMIT 5;", (save_id,))]
        except (sqlite3.Error, ValueError, AttributeError):
            return ""
        days = (now - (old[0][0] if old else 0)) / 1440
        lines.append(f"TIME PASSED SINCE THE LAST NEWS: about {days:.1f} days. What happens must fit that length.")
        if old:
            lines.append("PAST NEWS (go on from them or tell something else, never the same again):")
            lines += [r[1][len("[WORLD NEWS] "):] for r in reversed(old)]
        if coming:
            lines.append("PLANNED LATER BY THE AUTHOR (it must not happen now): " + "; ".join(coming))
        lines.append("A stat keeps the length it has now: replace its words, never pile up.")
        lines.append("2 or 3 news, at least one that people of the player's town would talk about.")
        names = {"fr": "French", "es": "Spanish", "de": "German", "it": "Italian", "pt": "Portuguese", "ru": "Russian"}
        language = guess_language(" ".join(said)) or names.get(getattr(load_config(), "language", "en"))
        if language and language != "English":
            lines.append(f"Write world_news in {language}; the stat values stay in the language they have.")
        return "\n".join(lines)

    def _fetch_world_tension(self) -> float:
        """Read World_Tension_Level from Universe_Meta.

        Returns:
            Float in [0.0, 1.0].  Defaults to _DEFAULT_TENSION if the key
            is absent or the stored value cannot be parsed as a float.
        """
        try:
            with get_connection(self._db_path) as conn:
                # The capital letters are those of worlds made before 2026-12: the studio writes the other.
                row = conn.execute(
                    "SELECT value FROM Universe_Meta WHERE key IN ('world_tension_level', 'World_Tension_Level') "
                    "ORDER BY key = 'world_tension_level' DESC LIMIT 1;",
                ).fetchone()
            if row is None:
                return _DEFAULT_TENSION
            return float(row[0])
        except Exception:
            return _DEFAULT_TENSION

    def _place(self, save_id: str, entity_id: str, starting: dict[str, dict[str, str]]) -> str:
        stats = {**starting.get(entity_id, {}), **self._event_sourcer.get_current_stats(save_id, entity_id)}
        return next((str(v).lower() for k, v in stats.items() if k.lower() == "location" and v), "")

    def _player_place(self, save_id: str, starting: dict[str, dict[str, str]]) -> str:
        with get_connection(self._db_path) as conn:
            players = [r[0] for r in conn.execute("SELECT entity_id FROM Entities WHERE entity_type = 'player';")]
        return next((p for eid in players if (p := self._place(save_id, eid, starting))), "")

    def _fetch_off_screen_entities(self, save_id: str) -> list[dict[str, Any]]:
        """Fetch all active non-player entities and their current stats.

        Args:
            save_id: The active save — used to look up State_Cache stats.

        Returns:
            List of entity snapshot dicts:
            {"entity_id", "name", "entity_type", "stats": {stat_key: stat_value}}.
        """
        placeholders = ",".join("?" * len(_CHRONICLER_ENTITY_TYPES))
        try:
            with get_connection(self._db_path) as conn:
                rows = conn.execute(
                    f"""
                    SELECT entity_id, name, entity_type FROM Entities
                    WHERE entity_type IN ({placeholders}) AND is_active = 1;
                    """,
                    _CHRONICLER_ENTITY_TYPES,
                ).fetchall()
        except Exception:
            return []

        from axiom.db_helpers import load_definition_stats
        starting = load_definition_stats(self._db_path)
        snapshots: list[dict[str, Any]] = []
        here = self._player_place(save_id, starting)
        for row in rows:
            entity_id, name, entity_type = row[0], row[1], row[2]
            if entity_type == "npc" and here and self._place(save_id, entity_id, starting) == here:
                continue  # with the player: the story moves them
            # The cache only holds what changed since the start of the game.
            stats = {**starting.get(entity_id, {}), **self._event_sourcer.get_current_stats(save_id, entity_id)}
            snapshots.append({
                "entity_id": entity_id,
                "name": name,
                "entity_type": entity_type,
                "stats": stats,
            })
        return snapshots
