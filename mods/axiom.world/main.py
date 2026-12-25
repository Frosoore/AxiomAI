"""mods/axiom.world/main.py

Official mod: axiom.world
Handles persistent world model: entities, stats, entity types, spatial map, and RulesEngine.
"""

from __future__ import annotations

import sqlite3
from typing import Any

from axiom.kernel.context import ModContext
from axiom.rules import RulesEngine
from axiom.schema import get_connection
from axiom.db_helpers import (
    gains_first,
    is_gauge,
    load_defined_stat_names,
    load_entity_meta,
    resolve_entity_id,
    resolve_location_id,
    unpaid_amounts,
)
from axiom.textfmt import fmt_num
from axiom.world_map import told_duration


NATIVE_ENTITY_TYPES = ["player", "npc", "faction", "world"]


def _load_rules(db_path: str) -> list[dict[str, Any]]:
    """Load active creator rules from the database."""
    if not db_path:
        return []
    try:
        from axiom.db_helpers import load_rules_for_session
        return load_rules_for_session(db_path)
    except Exception:
        return []


def _resolve_stat_key(raw_key: str, entity_stats: dict[str, str], aliases: dict[str, str] | None = None) -> str:
    """Prefer the entity's authored key (Santé) over a definition id (sante)."""
    from axiom.events import resolve_stat_key
    return resolve_stat_key(str(raw_key or "").strip(), entity_stats, aliases)


def _stat_aliases(db_path: str) -> dict[str, str]:
    from axiom.events import stat_key_aliases_from_definitions
    from axiom.schema import get_connection
    if not db_path:
        return {}
    with get_connection(db_path) as conn:
        return stat_key_aliases_from_definitions(conn)


# Alias resolution shared with the turn and the other mods (kernel helpers).
_load_defined_stats = load_defined_stat_names
_load_entity_meta = load_entity_meta
_resolve_entity_id = resolve_entity_id


def _stat_allowed_for_entity(db_path: str, entity_id: str, stat_key: str) -> bool:
    """True if the stat is unlinked (all types) or linked to this entity's type."""
    try:
        with get_connection(db_path) as conn:
            if not conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='Stat_Type_Links';"
            ).fetchone():
                return True
            links = [
                r[0] for r in conn.execute(
                    "SELECT type_id FROM Stat_Type_Links WHERE LOWER(stat_id) = LOWER(?);",
                    (stat_key,),
                )
            ]
            if not links:  # also match by Stat_Definitions.name (display vs id)
                row = conn.execute(
                    "SELECT stat_id FROM Stat_Definitions WHERE LOWER(name) = LOWER(?);",
                    (stat_key,),
                ).fetchone()
                if row:
                    links = [
                        r[0] for r in conn.execute(
                            "SELECT type_id FROM Stat_Type_Links WHERE stat_id = ?;", (row[0],)
                        )
                    ]
            if not links:
                return True
            etype = conn.execute(
                "SELECT entity_type FROM Entities WHERE entity_id = ?;", (entity_id,)
            ).fetchone()
            return True if not etype else etype[0] in links
    except sqlite3.Error:
        return True


def _is_numeric_stat(db_path: str, stat_key: str) -> bool:
    """True for a stat the universe defines as a number."""
    try:
        with get_connection(db_path) as conn:
            row = conn.execute(
                "SELECT value_type FROM Stat_Definitions WHERE LOWER(name) = LOWER(?) OR LOWER(stat_id) = LOWER(?);",
                (stat_key, stat_key),
            ).fetchone()
        return bool(row) and row[0] == "numeric"
    except sqlite3.Error:
        return False


def _amount(stat_key: str, delta: Any) -> tuple[str, float] | None:
    try:
        return stat_key.lower(), float(delta)
    except (TypeError, ValueError):
        return None


def _route(db_path: str, source_id: str, target_id: str) -> dict[str, Any] | None:
    """The quickest way between two places of the map: {"places", "km", "minutes"}."""
    from axiom.world_map import Roads
    try:
        with get_connection(db_path) as conn:
            roads = Roads.read(conn)
        found = roads.route(source_id, target_id)
        return found and {**found, "fastest_kmh": roads.fastest_kmh}
    except sqlite3.Error:
        return None


def _finish_journey(ctx: Any, raw_changes: list[Any], db_path: str) -> None:
    """The player asked to go somewhere from the map: unless the narrator put them elsewhere, they are there."""
    goal = (getattr(ctx, "travel", None) or {}).get("to")
    if not goal:
        return
    player = ctx.player_entity_id
    meta = _load_entity_meta(db_path)
    for change in raw_changes:
        if (isinstance(change, dict) and str(change.get("stat_key")).lower() == "location" and change.get("value")
                and _resolve_entity_id(change.get("entity_id", ""), ctx.all_stats, meta) == player):
            return
    raw_changes.append({"entity_id": player, "stat_key": "Location", "value": goal})


def _take_time_to_travel(ctx: Any, route: dict[str, Any]) -> None:
    """A journey from the map takes what the map says; one that the story tells, faster than
    anything of this world, too."""
    from_the_map = bool(getattr(ctx, "travel", None))
    if from_the_map or route["km"] * 60 > route["fastest_kmh"] * max(0, ctx.elapsed_minutes):
        ctx.elapsed_minutes = max(ctx.elapsed_minutes, route["minutes"])
        ctx.new_time = ctx.total_mins + ctx.elapsed_minutes


def journey_note(ctx: Any) -> dict[str, Any] | None:
    """What the narrator must tell when the player travels from the map."""
    trip = getattr(ctx, "travel", None)
    if not trip:
        return None
    way = [p for p in trip["places"][1:-1]]
    text = (
        f"(The player goes to {trip['name']} (ID: {trip['to']}), {trip['km']} km, about {told_duration(trip['minutes'])}"
        f"{', by way of ' + ', '.join(way) if way else ''}. Tell the way in a few lines, then the arrival: at the end of the answer the "
        f"player is there, Location is \"{trip['to']}\" and elapsed_minutes counts the way."
    )
    if trip.get("encounter"):
        text += f" On the way this happens: {trip['encounter']}"
    text += (
        " Only if the story really keeps them from arriving, tell what stops them and set Location to the ID of the place where "
        f"they are ({', '.join(trip['places'][:-1])}).)"
    )
    return {"position": "user", "text": text, "check": True}


def _validate_change(
    db_path: str,
    entity_id: str,
    stat_key: str,
    delta: Any,
    value: Any,
    all_stats: dict[str, dict[str, str]],
    defined_stats: set[str],
    *,
    plot_armor: bool = False,
) -> tuple[bool, str]:
    """Validate one proposed state change (unknown entity, undefined or unlinked stat,
    numeric resource going below zero). `plot_armor`: the Companion hero may drop to
    zero without the change being rejected."""
    if not entity_id:
        return False, "Missing entity_id in state change."
    if all_stats and entity_id not in all_stats:
        return False, f"Unknown entity: {entity_id}"
    if stat_key.lower() not in ("description", "location"):
        if stat_key.lower() not in defined_stats:
            return False, f"Stat '{stat_key}' is not defined in this universe. Custom stats are forbidden. Exact names: {', '.join(sorted(defined_stats))}"
        if not _stat_allowed_for_entity(db_path, entity_id, stat_key):
            return False, f"Stat '{stat_key}' is not linked to this entity's type."

    entity_stats = all_stats.get(entity_id, {})
    current_raw = entity_stats.get(stat_key)
    if current_raw is None:
        for k, v in entity_stats.items():
            if k.lower() == stat_key.lower():
                current_raw = v
                break
    try:
        current_val: float | None = float("0" if current_raw is None else current_raw)
    except ValueError:
        current_val = None  # non-numeric stat

    # If the LLM emitted both `"delta": 0` (from the JSON template) and an explicit
    # `"value"`, treat it as a `stat_set` so non-numeric stats like Location work (H3).
    use_value = value is not None and (delta is None or (delta == 0 and str(value) != ""))

    if use_value and not str(value).strip() and str(stat_key).lower() == "location":
        return False, f"{entity_id}.Location names no place."
    if not use_value and delta is not None:
        if current_val is None:
            return False, f"Cannot apply numeric delta to non-numeric stat {entity_id}.{stat_key}."
        try:
            result_val: float | None = current_val + float(delta)
        except (TypeError, ValueError):
            return False, f"delta must be numeric, got {type(delta).__name__}"
    elif value is not None:
        try:
            result_val = float(value)
        except (ValueError, TypeError):
            if _is_numeric_stat(db_path, stat_key):
                return False, f"Stat '{stat_key}' is a number: '{value}' is not."
            result_val = None  # any other stat accepts a text
    else:
        return False, f"State change for {entity_id}.{stat_key} has neither delta nor value."

    if current_val is not None and result_val is not None and current_val >= 0 and result_val < 0:
        if plot_armor:
            return True, ""
        return False, f"{entity_id} does not have enough {stat_key} (current: {current_val:.0f})"
    return True, ""


def on_gather_context(ctx: Any) -> None:
    """Hook: axiom.step:gather_context.

    Contributes persistent world entity context to the step.
    """
    db_path = getattr(ctx, "db_path", None)
    if not db_path or getattr(ctx, "spatial_context", None):
        return

    player_id = getattr(ctx, "player_entity_id", "player")
    stats = getattr(ctx, "all_stats", {}).get(player_id, {})
    loc = stats.get("Location")
    if not loc:
        for k, v in stats.items():
            if str(k).lower() == "location" and v:
                loc = v
                break
    if loc:
        try:
            from axiom.db_helpers import get_spatial_context
            ctx.spatial_context = get_spatial_context(db_path, loc)
        except Exception:
            pass


def _tell_death(ctx: Any) -> None:
    """The narrator writes the turn before the rules count: it learns the death at the next one."""
    from axiom.session import player_died_at

    batch = getattr(ctx, "write_batch", None)
    if batch is None or getattr(ctx, "mode", "Normal") == "Hardcore" or player_died_at(ctx.db_path, ctx.save_id, ctx.turn_id - 1):
        return
    batch.events.append((ctx.save_id, ctx.turn_id, "correction_hint", "system", {"hint": (
        "[THE PLAYER CHARACTER DIED in the turn before, by the rules of this world. Unless the player's action says otherwise "
        "(a miracle, another character, what comes after), tell this death and its consequences: they do not act as if alive. "
        "Do not mention this note.]")}))


def on_arbitrate_mutations(ctx: Any, custom_rules_provider: Any = None, *, mod_ctx: Any = None) -> None:
    """Hook: axiom.step:arbitrate_mutations.

    Validates raw state changes, applies them to all_stats and the write batch,
    queues a correction hint for the rejected ones and evaluates the RulesEngine
    cascade (creator rules + `axiom.world:custom_rules` contributions).
    """
    db_path = getattr(ctx, "db_path", "")
    all_stats = getattr(ctx, "all_stats", {})
    raw_changes = gains_first(getattr(ctx, "raw_state_changes", None) or [])
    _finish_journey(ctx, raw_changes, db_path)
    defined_stats = _load_defined_stats(db_path) if raw_changes else set()
    entity_meta = _load_entity_meta(db_path) if raw_changes else {}
    aliases = _stat_aliases(db_path)
    write_batch = getattr(ctx, "write_batch", None)
    save_id = getattr(ctx, "save_id", "")
    turn_id = getattr(ctx, "turn_id", getattr(ctx, "step_id", 0))
    player_id = getattr(ctx, "player_entity_id", "player")
    hero_id = getattr(ctx, "hero_entity_id", None)
    companion = getattr(ctx, "mode", "Normal") == "Companion"

    owed = {pair for debts in unpaid_amounts(db_path, raw_changes, all_stats)[0].values() for pair in debts}
    mutated_entities: set[str] = set()
    rejection_messages: list[str] = []

    for change in raw_changes:
        if not isinstance(change, dict):
            continue
        entity_id = _resolve_entity_id(change.get("entity_id", ""), all_stats, entity_meta)
        stat_key = _resolve_stat_key(change.get("stat_key", ""), all_stats.get(entity_id, {}), aliases)
        change["entity_id"] = entity_id
        change["stat_key"] = stat_key
        delta = change.get("delta")
        value = change.get("value")
        if stat_key.lower() == "location" and isinstance(value, str) and value:
            value = change["value"] = resolve_location_id(db_path, value)

        # A blow stronger than what is left brings to zero; refused, the character was immortal.
        is_plot_armor = (companion and hero_id is not None and entity_id == hero_id) or is_gauge(db_path, stat_key)
        valid, reason = _validate_change(
            db_path, entity_id, stat_key, delta, value, all_stats, defined_stats,
            plot_armor=is_plot_armor,
        )
        if valid and owed and _amount(stat_key, delta) in owed:  # the seller, for a price that nobody could pay
            ctx.rejected_changes_detailed.append({**change, "reason": f"{entity_id}.{stat_key}: this money was never paid"})
            continue
        if valid:
            payload: dict[str, Any] = {"entity_id": entity_id, "stat_key": stat_key}
            use_value = value is not None and (delta is None or (delta == 0 and str(value) != ""))
            if not use_value and delta is not None:
                try:
                    curr = float(all_stats.get(entity_id, {}).get(stat_key, 0))
                    new_val = curr + float(delta)
                    if is_plot_armor and curr >= 0.5 and 0 < new_val < 0.5:
                        new_val = -1  # 10.01 - 10: the narrator read 10, it is zero
                    if is_plot_armor and curr >= 0 and new_val < 0:
                        # Clamp Companion hero resource to 0 instead of going negative (H4).
                        new_val = 0.0
                        payload["value"] = "0"
                        event_type = "stat_set"
                        change = {**change, "value": "0"}
                        change.pop("delta", None)
                    else:
                        payload["delta"] = delta
                        event_type = "stat_change"
                    all_stats.setdefault(entity_id, {})[stat_key] = fmt_num(new_val)
                except (ValueError, TypeError):
                    payload["delta"] = delta
                    event_type = "stat_change"
            else:
                if is_plot_armor:
                    try:
                        curr_val = float(all_stats.get(entity_id, {}).get(stat_key, 0))
                        if curr_val >= 0 and float(value) < 0:
                            value = "0"
                            change = {**change, "value": "0"}
                    except (ValueError, TypeError):
                        pass
                payload["value"] = value
                event_type = "stat_set"
                ent_stats = all_stats.get(entity_id, {})
                old_loc = ent_stats.get("Location") or ent_stats.get(stat_key)
                all_stats.setdefault(entity_id, {})[stat_key] = str(value)
                if entity_id == player_id and stat_key.lower() == "location" and value and old_loc != value:
                    route = _route(db_path, old_loc, value) if old_loc else None
                    if route:
                        if route["km"]:
                            ctx.travel_note = f"Traveled to {value} ({route['km']} km)"
                        _take_time_to_travel(ctx, route)

            if write_batch is not None:
                write_batch.events.append((save_id, turn_id, event_type, entity_id, payload))
                write_batch.stat_changes.append(change)

            ctx.applied_changes.append(change)
            mutated_entities.add(entity_id)
        else:
            rejected = dict(change)
            rejected["reason"] = reason
            ctx.rejected_changes_detailed.append(rejected)
            msg = f"{entity_id}.{stat_key}: {reason}"
            ctx.rejected_changes.append(msg)
            rejection_messages.append(msg)

    # Correction loop: the narrator is told about the rejection on the next turn.
    # Lacking something is a failure of the story; the rest is only a wrong entry.
    lacking = [m for m in rejection_messages if "does not have enough" in m]
    wrong = [m for m in rejection_messages if m not in lacking]
    for messages, name in ((lacking, "queue_correction"), (wrong, "queue_data_error")):
        queue = getattr(ctx, name, None) or getattr(ctx, "queue_correction", None)
        if messages and callable(queue):
            queue("; ".join(messages))

    # Rules Engine evaluation — isolate 3rd-party custom_rules per mod so a
    # malformed rule faults only the offending mod, never axiom.world.
    base_rules = _load_rules(db_path)
    custom_rule_groups: list[tuple[str | None, list[dict[str, Any]]]] = []
    raw_custom = custom_rules_provider() if callable(custom_rules_provider) else None
    for item in raw_custom or []:
        if isinstance(item, tuple) and len(item) == 2 and isinstance(item[0], str):
            mid, extra = item
            if isinstance(extra, list):
                custom_rule_groups.append((mid, [r for r in extra if isinstance(r, dict)]))
            elif isinstance(extra, dict):
                custom_rule_groups.append((mid, [extra]))
        elif isinstance(item, list):
            custom_rule_groups.append((None, [r for r in item if isinstance(r, dict)]))
        elif isinstance(item, dict):
            custom_rule_groups.append((None, [item]))

    def _safe_eval_rules(entity_id: str, stats: dict[str, Any]) -> list[dict[str, Any]]:
        out_actions: list[dict[str, Any]] = []
        if base_rules:
            out_actions.extend(RulesEngine(base_rules).evaluate(entity_id, stats))
        for r_mod_id, r_list in list(custom_rule_groups):
            if not r_list:
                continue
            try:
                out_actions.extend(RulesEngine(r_list).evaluate(entity_id, stats))
            except Exception as r_err:
                if r_mod_id and mod_ctx is not None:
                    mod_ctx.report_fault(r_mod_id, "slot 'axiom.world:custom_rules'", r_err)
                else:
                    logger.warning("[axiom.world] Custom rule failed: %s", r_err)
                custom_rule_groups.remove((r_mod_id, r_list))
        return out_actions

    # The rules about the players hold every turn, not only when the narrator thought of a stat:
    # a leaking hull leaks whatever the story is about.
    players = {str(eid) for eid in getattr(ctx, "intents", None) or [player_id]} & set(all_stats)
    mutated_entities = set(mutated_entities) | players
    if (base_rules or custom_rule_groups) and mutated_entities:
        seen_signatures: set[str] = set()

        for depth in range(5):
            new_mutations: set[str] = set()
            for entity_id in list(mutated_entities):
                stats = all_stats.get(entity_id, {})
                triggered_actions = _safe_eval_rules(entity_id, stats)

                for action in triggered_actions:
                    act_type = action.get("type", "")
                    raw_target = action.get("target")
                    if raw_target and str(raw_target) != "*":
                        target_eid = _resolve_entity_id(str(raw_target), all_stats, entity_meta) or str(raw_target)
                    else:
                        target_eid = entity_id
                    if act_type == "stat_change":
                        act_val = action.get("delta") if "delta" in action else action.get("value")
                    else:
                        act_val = action.get("value")
                    sig = f"{target_eid}_{act_type}_{action.get('stat')}_{action.get('event')}_{act_val}"
                    if sig in seen_signatures:
                        continue
                    seen_signatures.add(sig)

                    if act_type == "trigger_event":
                        if "player_death" in str(action.get("event", "")).lower():
                            _tell_death(ctx)
                        if write_batch is not None:
                            write_batch.events.append((save_id, turn_id, "rule_trigger", target_eid, action))
                        ctx.triggered_rules.append(action)
                        continue

                    stat_key = action.get("stat")
                    if not stat_key:
                        if write_batch is not None:
                            write_batch.events.append((save_id, turn_id, "rule_trigger", target_eid, action))
                        ctx.triggered_rules.append(action)
                        continue

                    stat_key = _resolve_stat_key(stat_key, all_stats.get(target_eid, {}), aliases)
                    if act_type != "stat_change" and str(all_stats.get(target_eid, {}).get(stat_key)) == str(act_val):
                        continue  # already so
                    payload = {
                        "entity_id": target_eid,
                        "stat_key": stat_key,
                        "source_rule": action.get("rule_id"),
                    }
                    if act_type == "stat_change":
                        delta_val = act_val if act_val is not None else 0
                        payload["delta"] = delta_val
                        event_type = "stat_change"
                        try:
                            curr = float(all_stats.get(target_eid, {}).get(stat_key, 0))
                            nxt = curr + float(delta_val)
                            all_stats.setdefault(target_eid, {})[stat_key] = fmt_num(nxt)
                        except (ValueError, TypeError):
                            pass
                    else:
                        payload["value"] = act_val
                        event_type = "stat_set"
                        all_stats.setdefault(target_eid, {})[stat_key] = str(act_val)

                    if write_batch is not None:
                        write_batch.events.append((save_id, turn_id, event_type, target_eid, payload))
                        write_batch.events.append((save_id, turn_id, "rule_trigger", target_eid, action))

                    ctx.triggered_rules.append(action)
                    new_mutations.add(target_eid)

            if not new_mutations:
                break
            if depth == 4:
                # Iteration limit reached: possible infinite loop in creator rules.
                ctx.rule_chain_warning = True
                if write_batch is not None:
                    write_batch.events.append((
                        save_id, turn_id, "rule_engine_warning", "system",
                        {"message": "Maximum rule chaining depth (5) reached. Possible infinite loop detected."},
                    ))
            mutated_entities = new_mutations


def automatic_note(ctx: Any) -> dict[str, Any] | None:
    """What the rules of the creator do by themselves: counted by the AI too, it counts twice."""
    if not getattr(ctx, "db_path", ""):
        return None
    lines = []
    for rule in _load_rules(ctx.db_path):
        said = " and ".join(
            f"{c.get('stat')} {c.get('comparator')} {c.get('value')}" for c in (rule.get("conditions") or {}).get("clauses") or []
            if isinstance(c, dict))
        lines += [
            f"- {action.get('stat')} {float(action['delta']):+g} at each turn where {said}"
            for action in rule.get("actions") or [] if action.get("type") == "stat_change" and _is_number(action.get("delta"))
        ]
    if not lines:
        return None
    return {"position": "system", "check": True, "text": (
        "COUNTED BY THE GAME ITSELF (never put these in state_changes, the story may show them):\n" + "\n".join(lines[:12])
    )}


def _is_number(value: Any) -> bool:
    try:
        float(value)
    except (TypeError, ValueError):
        return False
    return True


def numbers_note(ctx: Any) -> dict[str, Any] | None:
    """The numbers of the player, next to their action: narrators count another purse otherwise."""
    stats = (getattr(ctx, "all_stats", None) or {}).get(ctx.player_entity_id) or {}
    shown = []
    for key, value in stats.items():
        try:
            float(value)
        except (TypeError, ValueError):
            continue
        if not str(key).startswith("__"):
            shown.append(f"{key} {fmt_num(value)}")
    if not shown:
        return None
    return {"position": "user", "text": f"({ctx.id_to_name.get(ctx.player_entity_id, 'The player')} now has exactly: {', '.join(shown)}; the story gives no other count.)"}


def init(ctx: ModContext) -> None:
    """Entry point for axiom.world mod."""
    # Declare and contribute official entity types
    for entity_type in NATIVE_ENTITY_TYPES:
        ctx.contribute_slot("axiom.world:entity_types", entity_type)

    ctx.contribute_slot("axiom.turn:prompt_sections", numbers_note)
    ctx.contribute_slot("axiom.turn:prompt_sections", automatic_note)
    ctx.contribute_slot("axiom.turn:prompt_sections", journey_note)
    ctx.register_hook("axiom.step:gather_context", on_gather_context)
    ctx.register_hook(
        "axiom.step:arbitrate_mutations",
        lambda turn_ctx: on_arbitrate_mutations(
            turn_ctx,
            lambda: ctx.get_slot_entries("axiom.world:custom_rules"),
            mod_ctx=ctx,
        ),
    )
