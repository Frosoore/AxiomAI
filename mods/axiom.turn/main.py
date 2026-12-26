"""mods/axiom.turn/main.py

Official mod: axiom.turn (Fabric API for turn pipeline & arbitration)
Orchestrates LLM inference, prompt assembly, output routing, filter chains, and arbitration.

This is the only orchestration of a turn (Session.take_turn and
ArbitratorEngine.process_turn both dispatch to the `axiom.kernel:execute_step` hook).

Fault policy inside the turn (§6.1): a contribution of another mod (prompt section,
output field handler, stream/final filter, `axiom.step:*` hook) that raises is ignored,
its mod is disabled and reported, and the turn goes on. Errors of the turn itself
(LLM unreachable, cancellation...) propagate unchanged to the caller.
"""

from __future__ import annotations

from typing import Any
import weakref

from axiom.kernel.context import ModContext
from axiom.mini_dico import is_secret
from axiom.options import SLOT as OPTIONS
from axiom.turn_contract import TurnResult, TurnStepContext
from mods.axiom.turn.arbitrator import ArbitratorEngine, TurnContext
from mods.axiom.turn.economy import last_turns, turns_not_summed_up
from mods.axiom.turn.prompt_sections import (
    _add_memory_sections,
    _apply_prompt_sections,
    _call_contribution,
    filter_final_text,
    _collect_prompt_sections,
)
from mods.axiom.turn.regenerate import on_regenerate_step

#: Extras key a caller uses to run the turn with its own engine (see process_turn).
ENGINE_EXTRA = "axiom.turn:engine"

# One engine per Session, kept across turns (lore embedding is done once per engine).
# The engine holds no game state: what must survive a turn (correction hints...) is
# save data, so a fresh engine after a reload or a rewind loses nothing.
_ENGINES: "weakref.WeakKeyDictionary[Any, ArbitratorEngine]" = weakref.WeakKeyDictionary()


def _get_engine(step_context: TurnStepContext, mod_ctx: ModContext) -> ArbitratorEngine:
    """Engine passed by the caller, else the one cached for this session."""
    engine = (step_context.extras or {}).get(ENGINE_EXTRA)
    session = step_context.session
    if engine is None and session is not None:
        try:
            engine = _ENGINES.get(session)
        except TypeError:  # unhashable / non weak-referenceable session object
            engine = None
        if engine is not None and getattr(engine, "_db_path", None) != step_context.db_path:
            engine = None
    if engine is None:
        engine = ArbitratorEngine(step_context.db_path)
        if session is not None:
            try:
                _ENGINES[session] = engine
            except TypeError:
                pass
    # Hooks and services are reached through this mod's context (public API).
    engine.kernel_registry = mod_ctx
    return engine


def _resolve_llm(step_context: TurnStepContext, mod_ctx: ModContext) -> Any:
    """step_context.llm wins if passed, otherwise the exclusive slot 'axiom.turn:llm_backend'."""
    if step_context.llm is not None:
        return step_context.llm
    backend_val = mod_ctx.get_slot("axiom.turn:llm_backend")
    if callable(backend_val):
        try:
            return backend_val(step_context)
        except TypeError:
            return backend_val()
    return backend_val


_JSON_TYPES = {"string": "...", "integer": 0, "number": 0, "boolean": False, "null": None}


def _example_of(schema: Any) -> Any:
    """What the narrator must fill in: a JSON Schema (``{"type": "array", "items": …}``)
    becomes an example of answer (``[{…}]``); an example stays as it is."""
    if not isinstance(schema, dict):
        return schema
    kind = schema.get("type")
    if kind == "array" and isinstance(schema.get("items"), dict):
        return [_example_of(schema["items"])]
    if kind == "object" and isinstance(schema.get("properties"), dict):
        return {name: _example_of(part) for name, part in schema["properties"].items()}
    if isinstance(kind, str) and kind in _JSON_TYPES:
        if schema.get("enum"):
            return " | ".join(map(str, schema["enum"]))
        return _JSON_TYPES[kind]
    return schema


def checked_fields(mod_ctx: ModContext) -> list[str]:
    """Fields of the data block that its second reading may correct: the stats, and those
    a mod contributes with ``"check": True``."""
    fields = [c["name"] for _mod, c in mod_ctx.get_slot_entries("axiom.turn:output_fields")
              if isinstance(c, dict) and c.get("check") and "name" in c]
    return (["state_changes"] if mod_ctx.is_mod_active("axiom.world") else []) + fields


def check_options(mod_ctx: ModContext) -> dict[str, dict[str, Any]]:
    """How the second reading treats the fields of mods whose ``"check"`` is a dict."""
    return {c["name"]: c["check"] for _mod, c in mod_ctx.get_slot_entries("axiom.turn:output_fields")
            if isinstance(c, dict) and isinstance(c.get("check"), dict) and "name" in c}


def _shape(fields: dict[str, Any]) -> str:
    """The example of the block, one field by line: AIs write theirs as they see it, and every space is paid for."""
    import json
    return "{\n" + ",\n".join(f"{json.dumps(k)}: {json.dumps(v)}" for k, v in fields.items()) + "\n}"


def build_dynamic_tool_call_schema(mod_ctx: ModContext, only: list[str] | None = None) -> str:
    """Build the JSON tool call schema instructions dynamically based on registered output fields (M5).

    If an output field is not registered (e.g. inventory_changes when axiom.inventory is disabled),
    it is not requested in the prompt, saving tokens and keeping turns hermetic.
    ``only``: just these fields and their instructions (second reading of the block).
    """
    import re
    entries = mod_ctx.get_slot_entries("axiom.turn:output_fields")
    contributed_fields: dict[str, Any] = {}
    extra_rules: list[str] = []

    import json as _json
    for mod_id, contrib in entries:
        try:
            if isinstance(contrib, tuple) and len(contrib) == 2:
                contributed_fields[str(contrib[0])] = 0
            elif isinstance(contrib, dict):
                if "name" in contrib:
                    fname = str(contrib["name"])
                    if only is not None and fname not in only:
                        continue
                    schema = contrib.get("schema", 0)
                    # Validate JSON serializability per-mod so a faulty schema disables only this mod.
                    _json.dumps(schema)
                    instr = contrib.get("instruction") or contrib.get("description")
                    contributed_fields[fname] = _example_of(schema)
                    if instr:
                        formatted = f"{fname.upper()}: {instr}"
                        if formatted not in extra_rules:
                            extra_rules.append(formatted)
                else:
                    for fname in contrib:
                        contributed_fields[str(fname)] = 0
        except Exception as err:
            mod_ctx.report_fault(mod_id, "slot 'axiom.turn:output_fields' schema", err)

    rules = [
        "1. FACTIONS: Adjust dialogue based on entity 'Reputation' or 'Alliance'.",
    ]
    rule_idx = 2
    for r in extra_rules:
        clean_r = re.sub(r"^\d+\.\s*", "", r)
        rules.append(f"{rule_idx}. {clean_r}")
        rule_idx += 1
    rules.append(f"{rule_idx}. CONTINUITY: Advance the scene based on the actors' intents and dialogue. NEVER invent new dialogue, decisions, or actions for the player.")

    json_obj: dict[str, Any] = {}
    world_active = True
    if hasattr(mod_ctx, "is_mod_active"):
        world_active = mod_ctx.is_mod_active("axiom.world")

    if world_active:
        json_obj["state_changes"] = [{"entity_id": "...", "stat_key": "...", "delta": 0, "value": "..."}]
        json_obj["session_lore"] = [{"name": "...", "content": "...", "category": "General"}]

    for k, v in contributed_fields.items():
        if k not in json_obj:
            json_obj[k] = v

    if only is not None:
        return (
            "FIELDS:\n" + "\n".join(f"- {r}" for r in extra_rules) + "\n\n"
            + _json.dumps({k: json_obj[k] for k in only if k in json_obj}, indent=1)
        )

    json_obj["narrative_events"] = ["event_id"]
    json_obj["scene_pace"] = "deliberate"
    json_obj["game_state_tag"] = "exploration"

    rules_str = "\n".join(rules)
    import json as _json
    json_str = _shape(json_obj)

    return (
        "At the end of your response, append exactly one fenced JSON block using ~~~json.\n"
        "Allowed game_state_tag values: 'exploration', 'combat', 'dialogue', 'tension'.\n\n"
        f"CRITICAL RULES:\n{rules_str}\n\n"
        f"~~~json\n{json_str}\n~~~\n"
    )


def _route_output_fields(ctx: TurnContext, mod_ctx: ModContext) -> None:
    where = "slot 'axiom.turn:output_fields'"
    for mod_id, contrib in mod_ctx.get_slot_entries("axiom.turn:output_fields"):
        if isinstance(contrib, tuple) and len(contrib) == 2:
            pairs = [contrib]
        elif isinstance(contrib, dict):
            if "name" in contrib:
                handler = contrib.get("handler")
                pairs = [(contrib["name"], handler)] if callable(handler) else []
            else:
                pairs = list(contrib.items())
        else:
            continue
        for field_name, handler in pairs:
            if field_name in ctx.parsed_tool_call and callable(handler):
                ok, _ = _call_contribution(
                    mod_ctx, mod_id, where, handler, ctx.parsed_tool_call[field_name], ctx
                )
                if not ok:
                    break  # the mod is disabled: skip its other fields


def on_execute_step(step_context: TurnStepContext, mod_ctx: ModContext) -> None:
    """Hook: axiom.kernel:execute_step.

    Main entry point for turn orchestration called by Session.
    """
    from axiom.kernel.patcher import step_patch_freeze

    with step_patch_freeze():
        _execute_step_locked(step_context, mod_ctx)


def _execute_step_locked(step_context: TurnStepContext, mod_ctx: ModContext) -> None:
    db_path = step_context.db_path
    engine = _get_engine(step_context, mod_ctx)
    llm = _resolve_llm(step_context, mod_ctx)
    engine.configure(llm, step_context.vector_memory, step_context.time_llm)

    intents = dict(step_context.intents or ({"player": step_context.input} if step_context.input else {}))
    hero_entity_id = step_context.hero_entity_id
    player_entity_id = next((aid for aid in intents if aid != hero_entity_id), "player") if intents else "player"
    combined_text = " ".join(intents.values()) if intents else ""

    session = step_context.session
    history = step_context.history
    if history is None:
        history = session._load_history() if session is not None else []
    system_prompt = step_context.system_prompt
    if system_prompt is None:
        system_prompt = getattr(session, "_system_prompt", "")

    _epoch_mgr = getattr(session, "_epoch_manager", None) if session is not None else None
    if _epoch_mgr is not None:
        _epoch_checker = lambda m=_epoch_mgr: m.current
    elif session is not None and hasattr(session, "epoch"):
        _epoch_checker = lambda: session.epoch
    else:
        _epoch_checker = None

    ctx = TurnContext(
        save_id=step_context.save_id,
        step_id=step_context.step,
        user_input=combined_text,
        player_entity_id=player_entity_id,
        verbosity=step_context.verbosity_level,
        intents=intents,
        history=last_turns(list(history), turns_not_summed_up(mod_ctx, db_path, step_context.save_id, step_context.step)),
        universe_system_prompt=system_prompt,
        mode=step_context.mode,
        hero_entity_id=hero_entity_id,
        temperature=step_context.temperature,
        top_p=step_context.top_p,
        min_p=getattr(step_context, "min_p", 0.1),
        dry_multiplier=getattr(step_context, "dry_multiplier", 0.8),
        auto_commit=step_context.auto_commit,
        db_path=db_path,
        data_root=getattr(session, "_data_root", None),
        vector_memory=step_context.vector_memory,
        llm=llm,
        time_llm=step_context.time_llm or llm,
        epoch=step_context.epoch,
        epoch_checker=_epoch_checker,
        travel=dict(step_context.extras.get("axiom.world:travel") or {}),
    )
    ctx.llm_is_explicit = bool(getattr(session, "_llm_is_explicit", step_context.llm is not None))
    faulted_before = set(mod_ctx.get_faulted_mods())

    # Step 1: Context Gathering (fires axiom.step:gather_context once)
    engine.step_1_gather_context(ctx)

    # Step 2: Prompt Building & Slot Injection
    ctx.tool_call_schema = build_dynamic_tool_call_schema(mod_ctx)
    ctx.checked_fields = checked_fields(mod_ctx)
    ctx.check_options = check_options(mod_ctx)
    ctx.check_schema = build_dynamic_tool_call_schema(mod_ctx, ctx.checked_fields) if "state_changes" in ctx.checked_fields else ""
    sections = _collect_prompt_sections(ctx, mod_ctx)
    ctx.check_sections = [s["text"] if s["check"] is True else s["check"] for s in sections if s.get("check")]
    _add_memory_sections(ctx, sections)
    engine.step_2_build_prompt(ctx)
    _apply_prompt_sections(ctx, sections)

    # Step 3: Inference Execution with stream_filter chain (faulty filters isolated by the kernel)
    base_stream_cb = step_context.stream_token_callback

    def filtered_stream_cb(token: str) -> None:
        tok = mod_ctx.apply_slot_chain("axiom.turn:stream_filter", token)
        if tok is not None and base_stream_cb is not None:
            base_stream_cb(tok)

    engine.step_3_execute_inference(ctx, stream_cb=filtered_stream_cb if base_stream_cb else None)

    # Step 4: Parse Response & output_fields routing & final_text_filter chain
    engine.step_4_parse_response(ctx)
    if not ctx.narrative_text.strip():  # it happens now and then: ask once more before giving up
        engine.step_3_execute_inference(ctx, stream_cb=filtered_stream_cb if base_stream_cb else None)
        engine.step_4_parse_response(ctx)
    if not ctx.narrative_text.strip():
        # A turn without a story would be saved with the player's words in its place.
        from axiom.backends.failures import failure
        raise failure("ai_empty")
    # The fields first: a mod may show in the text what it made of its field (a dice roll).
    _route_output_fields(ctx, mod_ctx)
    ctx.narrative_text = filter_final_text(mod_ctx, ctx.narrative_text, ctx)
    # The answer is read and routed: mods derive from it what arbitration needs
    # (e.g. axiom.time: elapsed minutes, Timekeeper fallback).
    mod_ctx.invoke_hook("axiom.step:response_parsed", ctx)

    # Step 5: Rules & Stats Arbitration
    engine.step_5_arbitrate_rules(ctx)

    # Step 6: Mutation Staging
    engine.step_6_stage_mutations(ctx)

    faulted = {
        mod_id: reason
        for mod_id, reason in mod_ctx.get_faulted_mods().items()
        if mod_id not in faulted_before
    }

    # Populate final step result
    step_context.result = TurnResult(
        narrative_text=ctx.narrative_text,
        applied_changes=ctx.applied_changes,
        rejected_changes=ctx.rejected_changes_detailed,
        inventory_changes=ctx.inventory_changes,
        applied_modifiers=ctx.applied_modifiers,
        triggered_rules=ctx.triggered_rules,
        rule_chain_warning=ctx.rule_chain_warning,
        game_state_tag=ctx.game_state_tag,
        player_entity_id=ctx.player_entity_id,
        elapsed_minutes=ctx.elapsed_minutes,
        scene_pace=ctx.scene_pace,
        in_game_time=ctx.new_time,
        lore_hits=[e for e in ctx.lore_book_subset if not is_secret(e)],  # the player reads them
        image_path=getattr(ctx, "image_path", None),
        batch=ctx.write_batch,
        faulted_mods=faulted,
    )
    ctx.result = step_context.result


def init(ctx: ModContext) -> None:
    """Entry point for axiom.turn mod."""
    # Register the main turn execution hook (critical: its errors reach the caller).
    ctx.register_hook("axiom.kernel:execute_step", lambda step_ctx: on_execute_step(step_ctx, ctx))
    ctx.register_hook("axiom.kernel:regenerate_step", lambda step_ctx: on_regenerate_step(step_ctx, ctx))
    ctx.contribute_slot(OPTIONS, {
        "name": "world", "title": "What the AI is told of the world", "saves": ["prompt"],
        "choices": ["all", "main", "minimum"], "normal": "all", "balanced": "main", "light": "minimum", "local": "minimum",
        "loses": "The AI knows less of the background far from the scene: history, distant powers, side characters.",
    })
    ctx.contribute_slot(OPTIONS, {
        "name": "history", "title": "Past turns read again by the AI", "saves": ["prompt"],
        "min": 3, "max": 20, "normal": 20, "balanced": 12, "light": 6, "local": 8,
        "loses": "Details of older turns come back only through the memory.",
    })
    ctx.contribute_slot(OPTIONS, {
        "name": "second_reading", "title": "Second reading of the story", "saves": ["requests"], "normal": True, "light": False,
        "loses": "Objects, payments and places are counted wrong more often (online AI only).",
    })
    ctx.on_cleanup(_ENGINES.clear)
