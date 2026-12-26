"""mods/axiom.turn/regenerate.py

Regeneration of the narration of a turn (hook `axiom.kernel:regenerate_step`): same
prompt and same mod sections as a turn, but prose only: no rule, stat or inventory is
re-evaluated. The kernel (`axiom.regenerate`) stores the variant.
"""

from __future__ import annotations

import re
import sqlite3
from typing import Any

from axiom.kernel.context import ModContext
from axiom.turn_contract import TurnStepContext
from axiom.logger import logger
from axiom.prompts import DEFAULT_VERBOSITY_LEVEL, format_entity_stats_block
from mods.axiom.turn.arbitrator import ArbitratorEngine, TurnContext, fate_of, is_about_one_character, _filter_kwargs
from mods.axiom.turn.economy import last_turns, turns_not_summed_up, world_of
from mods.axiom.turn.narrative_prompt import NARRATIVE_TOOL_CALL_SCHEMA, build_narrative_prompt
from mods.axiom.turn.prompt_sections import (
    _add_memory_sections,
    _apply_prompt_sections,
    _collect_prompt_sections,
    filter_final_text,
)

# Replaces the state-change JSON instructions of the turn prompt: a variant is
# prose only (no rule or stat is re-evaluated).
_VARIANT_INSTRUCTION = (
    "You are generating a new variant. Do NOT output any JSON tool calls: "
    "write prose only, no code fence, JSON block or tool call."
)

# A fenced JSON block (~~~json / ```json / ~~~ / ```), closed or running to the end.
_FENCED_JSON = re.compile(r"\s*(~~~|```)(?:json)?\s*[\[{].*?(?:\1|\Z)", re.DOTALL | re.IGNORECASE)
# Start of an unfenced JSON object ({"key": ...).
_JSON_OBJECT_START = re.compile(r'\{\s*"[^"\n]+"\s*:')

# Mapping verbosité → plafond de tokens (aligné sur l'arbitrator).
_VERBOSITY_TO_TOKENS = {"short": 300, "balanced": 600, "talkative": 1200}

# Start of a JSON fence in the live stream, and how much text may hide its beginning.
_STREAM_FENCE = re.compile(r"(?:~~~|```)\s*(?:json\b|\r?\n\s*[\[{])", re.IGNORECASE)
_STREAM_KEEP_TAIL = 14


def _object_end(text: str, start: int) -> int:
    """Index after the brace closing the one at `start`, len(text) if it never closes."""
    depth, in_string, escaped = 0, False, False
    for i in range(start, len(text)):
        char = text[i]
        if in_string:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                in_string = False
        elif char == '"':
            in_string = True
        elif char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return i + 1
    return len(text)


def strip_json_block(text: str) -> str:
    """Remove the JSON tool-call blocks from narrative prose: the fenced ones, and a bare
    object ending the text. Braces inside the prose are kept, with what follows them."""
    cleaned = _FENCED_JSON.sub("", text or "").strip()
    for match in _JSON_OBJECT_START.finditer(cleaned):
        if _object_end(cleaned, match.start()) == len(cleaned):
            return cleaned[:match.start()].strip()
    return cleaned


def _read_scene(ctx: TurnContext, step_context: TurnStepContext, mod_ctx: ModContext) -> dict[str, str]:
    """Fill the context with the world as it was just before the turn; names by entity id."""
    from axiom.events import EventSourcer

    engine = ArbitratorEngine(ctx.db_path, kernel_registry=mod_ctx._registry)
    engine._player_entity_id = ctx.player_entity_id
    engine._active_actor_ids = list(ctx.intents)
    engine._lore_up_to = ctx.state_turn_id
    try:
        engine._read_universe_context(ctx)
        ctx.all_stats = EventSourcer(ctx.db_path).state_at(ctx.save_id, up_to_turn_id=ctx.state_turn_id)
        wanted = engine._identify_relevant_entities(
            ctx.save_id, ctx.combined_intents_text, ctx.history, [], ctx.all_stats
        ) | set(ctx.intents)
        ctx.relevant_stats = {eid: stats for eid, stats in ctx.all_stats.items() if eid in wanted}
        ctx.lore_book_subset = engine._fetch_relevant_lore(
            ctx.save_id, ctx.combined_intents_text, history=ctx.history
        )
    except (sqlite3.Error, FileNotFoundError):
        logger.warning("Regeneration without the world's context.", exc_info=True)
    return ctx.id_to_name or {}


def _recorded_facts(ctx: TurnContext) -> str:
    """What the turn changed: the game keeps it, so the new text must tell the same results."""
    import json

    from axiom.kernel.registry import get_active_registry
    from axiom.schema import get_connection

    registry = get_active_registry()
    kinds = ("stat_change", "stat_set", "inventory_add", "inventory_remove", "inventory_move")
    lines: list[str] = []
    with get_connection(ctx.db_path) as conn:
        rows = conn.execute(
            f"SELECT event_type, target_entity, payload FROM Event_Log WHERE save_id = ? AND turn_id = ? "
            f"AND event_type IN ({','.join('?' * len(kinds))}) ORDER BY event_id;",
            (ctx.save_id, ctx.turn_id, *kinds),
        ).fetchall()
    for kind, target, raw in rows:
        data = json.loads(raw)
        if data.get("undone") or data.get("source") == "dynamics" or data.get("source_rule"):
            continue
        who = ctx.id_to_name.get(data.get("entity_id") or target, data.get("entity_id") or target)
        if kind == "stat_change":
            lines.append(f"- {who}: {data.get('stat_key')} {float(data.get('delta') or 0):+g}")
        elif kind == "stat_set":
            lines.append(f"- {who}: {data.get('stat_key')} is now {data.get('value')}")
        else:
            where = data.get("dest_holder_id") or data.get("holder_id") or who
            lines.append(f"- {kind[10:]} {data.get('quantity', 1)} {data.get('item_id')} ({ctx.id_to_name.get(where, where)})")
        for mod_id, entry in registry.get_slot_entries("axiom.turn:recorded_changes") if registry is not None else []:
            others = [k for k in entry.get("events") or () if k not in kinds]
            for kind, raw in conn.execute(
                f"SELECT event_type, payload FROM Event_Log WHERE save_id = ? AND turn_id = ? AND event_type IN ({','.join('?' * len(others))}) "
                "ORDER BY event_id;", (ctx.save_id, ctx.turn_id, *others),
            ).fetchall():
                data = json.loads(raw)
                try:
                    told = None if data.get("undone") else entry["describe"](conn, ctx.save_id, kind, data)
                except (Exception, SystemExit) as err:
                    registry.report_fault(mod_id, "slot 'axiom.turn:recorded_changes'", err)
                    break
                if told and told.get("text"):
                    lines.append(f"- {ctx.id_to_name.get(told.get('entity_id'), told.get('entity_id') or '')}: {told['text']}")
    if not lines:
        return "ALREADY RECORDED: this turn changed no stat, no place and no object. Your new text must not change any."
    return (
        "ALREADY RECORDED (the game keeps these results of the turn; your new text must tell the same results, with "
        "other words and other details, and no other gain, loss, wound or journey; never quote this list or its numbers in the story):\n" + "\n".join(lines)
    )


def _build_variant_prompt(step_context: TurnStepContext, mod_ctx: ModContext) -> TurnContext:
    """The turn with its narration prompt (`prompt_messages`), with the prose-only instruction instead of the JSON schema."""
    intents = dict(step_context.intents)
    config = step_context.config
    ctx = TurnContext(
        save_id=step_context.save_id,
        step_id=step_context.step,
        user_input=step_context.input,
        player_entity_id=next((a for a in intents if a != step_context.hero_entity_id), "player"),
        hero_entity_id=step_context.hero_entity_id,
        verbosity=step_context.verbosity_level,
        intents=intents,
        history=last_turns(list(step_context.history or []), turns_not_summed_up(
            mod_ctx, step_context.db_path, step_context.save_id, step_context.step)),
        universe_system_prompt=step_context.system_prompt or "",
        mode=step_context.mode,
        combined_intents_text=" ".join(intents.values()) or step_context.input,
        db_path=step_context.db_path,
        temperature=step_context.temperature,
        top_p=step_context.top_p,
        min_p=step_context.min_p,
        dry_multiplier=step_context.dry_multiplier,
        auto_commit=False,
        is_regeneration=True,
    )
    names = _read_scene(ctx, step_context, mod_ctx)
    facts = ""
    try:
        from axiom.db_helpers import get_spatial_context
        from axiom.schema import get_connection
        from mods.axiom.time.storage import get_in_game_minutes_at

        place = ctx.all_stats.get(ctx.player_entity_id, {}).get("Location")
        ctx.spatial_context = get_spatial_context(ctx.db_path, place) if place else {}
        with get_connection(ctx.db_path) as conn:
            ctx.total_mins = get_in_game_minutes_at(conn, ctx.save_id, ctx.state_turn_id)
            ctx.triggered_events = [dict(r) for r in conn.execute(
                "SELECT e.event_id, e.title, e.description FROM Scheduled_Events e JOIN Fired_Scheduled_Events f "
                "ON e.event_id = f.event_id WHERE f.save_id = ? AND f.fired_turn_id = ?;", (ctx.save_id, ctx.turn_id))]
        clock = mod_ctx.get_service("time")
        ctx.time_ctx = clock.format_time(ctx.db_path, ctx.total_mins) if clock is not None else ""
        facts = _recorded_facts(ctx)
    except (sqlite3.Error, FileNotFoundError, ValueError):
        logger.warning("Regeneration without the moment of the turn.", exc_info=True)
    sections = _collect_prompt_sections(ctx, mod_ctx)
    _add_memory_sections(ctx, sections)
    world = world_of(ctx)
    ctx.prompt_messages = build_narrative_prompt(
        universe_system_prompt=world["system"],
        entity_stats_block=format_entity_stats_block(
            [
                {
                    "entity_id": eid,
                    "name": names.get(eid, eid),
                    "entity_type": ctx.id_to_type.get(eid, "unknown"),
                    "description": world["describe"](eid),
                    "stats": stats,
                }
                for eid, stats in ctx.relevant_stats.items()
            ],
            stat_definitions=ctx.stat_definitions,
        ),
        rag_chunks=ctx.memory_lines,
        history=ctx.history,
        intents={names.get(eid, eid): text for eid, text in intents.items()},
        player_persona=ctx.player_persona,
        setup_answers=ctx.setup_answers,
        lore_book=world["entries"],
        global_lore=world["lore"],
        hero_entity_id=names.get(ctx.hero_entity_id, ctx.hero_entity_id) if ctx.hero_entity_id else None,
        verbosity_level=ctx.verbosity,
        current_time_str=ctx.time_ctx or None,
        scheduled_events=ctx.triggered_events,
        spatial_context=ctx.spatial_context or None,
        mode=ctx.mode,
        basic_prompt=getattr(config, "basic_prompt", "") or "",
        negative_prompt=getattr(config, "negative_prompt", "") or "",
        tool_call_schema=_VARIANT_INSTRUCTION,
        one_character=is_about_one_character(ctx),
        fate=fate_of(ctx),
    )
    # The universe's own system prompt may also ask for JSON. Done BEFORE the mod
    # sections are inserted, so that a section containing `~~~json` is kept.
    for msg in ctx.prompt_messages:
        if msg["role"] == "system":
            content = msg["content"].replace(NARRATIVE_TOOL_CALL_SCHEMA, _VARIANT_INSTRUCTION)
            content = content.replace("You MUST end your response with a JSON block", _VARIANT_INSTRUCTION)
            msg["content"] = re.sub(r"~~~json.*?~~~", _VARIANT_INSTRUCTION, content, flags=re.DOTALL)
    _apply_prompt_sections(ctx, sections, tail_marker=_VARIANT_INSTRUCTION)
    if facts:
        ctx.prompt_messages.append({"role": "system", "content": facts})
    return ctx


def on_regenerate_step(step_context: TurnStepContext, mod_ctx: ModContext) -> None:
    """Hook: axiom.kernel:regenerate_step. Puts the new prose in `step_context.result`."""
    llm = step_context.llm
    on_token = step_context.stream_token_callback
    turn = _build_variant_prompt(step_context, mod_ctx)
    prompt = turn.prompt_messages

    stops = ["\nUser:", "\nPlayer:", "\n[User]", "<|eot_id|>"]
    for actor_id in step_context.intents:
        stops.extend([f"\n{actor_id}:", f"\n[{actor_id}]"])
    max_tokens = _VERBOSITY_TO_TOKENS.get(
        step_context.verbosity_level.lower(),
        _VERBOSITY_TO_TOKENS[DEFAULT_VERBOSITY_LEVEL],
    )
    samplers = {
        name: value
        for name in ("min_p", "dry_multiplier")
        if (value := getattr(step_context, name)) is not None
    }

    def _emit_token(chunk: str) -> None:
        if not chunk:
            return
        filtered = mod_ctx.apply_slot_chain("axiom.turn:stream_filter", chunk)
        if isinstance(filtered, str):
            chunk = filtered
        if chunk:
            on_token(chunk)

    # A trailing ~~~json / ```json fence (or a bare one followed by JSON) is hidden
    # from the live stream.
    narrative_text = ""
    stream_buf = ""
    in_fence = False
    for token in llm.stream_tokens(
        prompt,
        temperature=step_context.temperature,
        top_p=step_context.top_p,
        stop_sequences=stops,
        max_tokens=max_tokens,
        **_filter_kwargs(llm.stream_tokens, samplers),
    ):
        narrative_text += token
        if on_token is None or in_fence:
            continue
        if not stream_buf and "~" not in token and "`" not in token:
            _emit_token(token)
            continue
        stream_buf += token
        m_fence = _STREAM_FENCE.search(stream_buf)
        if m_fence is not None:
            if m_fence.start() > 0:
                _emit_token(stream_buf[:m_fence.start()])
            stream_buf = ""
            in_fence = True
        elif len(stream_buf) > _STREAM_KEEP_TAIL:
            emit = stream_buf[:-_STREAM_KEEP_TAIL]
            stream_buf = stream_buf[-_STREAM_KEEP_TAIL:]
            _emit_token(emit)
    if on_token is not None and not in_fence and stream_buf:
        _emit_token(stream_buf)

    # A model that emits a JSON block anyway must not have it stored in the variant.
    narrative_text = strip_json_block(narrative_text)
    turn.narrative_text = narrative_text
    step_context.result = filter_final_text(mod_ctx, narrative_text, turn)
