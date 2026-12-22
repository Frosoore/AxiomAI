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

from axiom.arbitrator import ArbitratorEngine, ArbitratorResult, TurnContext
from axiom.backends.base import GenerationCancelled
from axiom.kernel.context import ModContext
from axiom.kernel.step_context import KernelStepContext

#: Extras key a caller uses to run the turn with its own engine (see process_turn).
ENGINE_EXTRA = "axiom.turn:engine"

# One engine per Session, kept across turns (lore embedding is done once per engine).
# The engine holds no game state: what must survive a turn (correction hints...) is
# save data, so a fresh engine after a reload or a rewind loses nothing.
_ENGINES: "weakref.WeakKeyDictionary[Any, ArbitratorEngine]" = weakref.WeakKeyDictionary()


def _get_engine(step_context: KernelStepContext, mod_ctx: ModContext) -> ArbitratorEngine:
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


def _resolve_llm(step_context: KernelStepContext, mod_ctx: ModContext) -> Any:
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


def _call_contribution(mod_ctx: ModContext, mod_id: str, where: str, func: Any, *args: Any) -> tuple[bool, Any]:
    """Call one mod contribution; on error disable that mod and go on (§6.1)."""
    try:
        return True, func(*args)
    except GenerationCancelled:
        raise
    except Exception as err:
        mod_ctx.report_fault(mod_id, where, err)
        return False, None


#: Positions of a prompt section (DOC §7.1.3, SillyTavern model):
#: - "system" / "after_system": appended to the system message; "before_system": prepended;
#: - "after_lore": inserted after lore / before tool instructions;
#: - "pre_history": inserted as system message before conversation history;
#: - "post_history": inserted as system message after history and before user turn;
#: - "user": appended to the true player turn message;
#: - "in_chat": a system message inserted ``depth`` messages before the end of the prompt;
#: - "rag" / "context": added to the retrieved-memories block.
SECTION_POSITIONS = (
    "system", "after_system", "before_system", "after_lore",
    "pre_history", "post_history", "user", "in_chat", "rag", "context"
)


class PromptSectionError(ValueError):
    """A prompt section contribution does not follow the documented format."""


def _as_int(value: Any, what: str) -> int:
    if isinstance(value, bool):
        raise PromptSectionError(f"{what} must be an integer, got {value!r}")
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        raise PromptSectionError(f"{what} must be an integer, got {value!r}") from None


def normalize_prompt_section(item: Any) -> dict[str, Any] | None:
    """Validate one prompt section and return {position, depth, text, order} (None = nothing).

    Accepted forms (see ``axiom.kernel.api.PUBLIC_SLOTS``):
    - ``"text"`` (position "system");
    - ``{"position", "text" | "content", "depth", "order" | "priority"}``;
    - ``(position, text)``, ``(position, depth, text)``,
      ``(id, position, depth, text)``, ``(id, position, depth, text, order)``.
    Anything else raises :class:`PromptSectionError` with the reason.
    """
    if item is None:
        return None
    if isinstance(item, str):
        position, depth, text, order = "system", 0, item, 0
    elif isinstance(item, dict):
        position = item.get("position", "system")
        text = item.get("text", item.get("content", ""))
        depth = _as_int(item.get("depth", 0), "'depth'")
        order = _as_int(item.get("order", item.get("priority", 0)), "'order'")
    elif isinstance(item, (tuple, list)):
        n = len(item)
        if n == 2:
            position, text = item
            depth, order = 0, 0
        elif n == 3:
            position, depth, text = item[0], _as_int(item[1], "depth (2nd element)"), item[2]
            order = 0
        elif n == 4:
            position, depth, text = item[1], _as_int(item[2], "depth (3rd element)"), item[3]
            order = 0
        elif n == 5:
            position, depth, text = item[1], _as_int(item[2], "depth (3rd element)"), item[3]
            order = _as_int(item[4], "order (5th element)")
        else:
            raise PromptSectionError(
                f"a tuple section has 2 to 5 elements "
                f"((id, position, depth, text, order)), got {n}"
            )
    else:
        raise PromptSectionError(f"unsupported section type {type(item).__name__}")

    if position not in SECTION_POSITIONS:
        raise PromptSectionError(
            f"unknown position {position!r} (expected one of {', '.join(SECTION_POSITIONS)})"
        )
    if text is None:
        return None
    if not isinstance(text, str):
        raise PromptSectionError(f"section text must be a string, got {type(text).__name__}")
    if not text.strip():
        return None
    return {"position": position, "depth": depth, "text": text, "order": order}


def _resolve_prompt_section(raw_item: Any, ctx: TurnContext) -> dict[str, Any] | None:
    """Build (callables, ``builder`` dicts) then validate one contribution."""
    item = raw_item(ctx) if callable(raw_item) else raw_item
    if isinstance(item, dict) and callable(item.get("builder")):
        item = {**item, "text": item["builder"](ctx)}
        item.pop("builder", None)
    return normalize_prompt_section(item)


def _collect_prompt_sections(ctx: TurnContext, mod_ctx: ModContext) -> list[dict[str, Any]]:
    """Build and validate every contributed section (before the prompt is assembled);
    a contribution that raises or does not follow the format disables its mod
    (reported with the reason) and the turn goes on."""
    sections: list[dict[str, Any]] = []
    for mod_id, raw_item in mod_ctx.get_slot_entries("axiom.turn:prompt_sections"):
        ok, section = _call_contribution(
            mod_ctx, mod_id, "slot 'axiom.turn:prompt_sections'", _resolve_prompt_section, raw_item, ctx
        )
        if ok and section is not None:
            sections.append(section)
    # Stable sort: by order, then depth; equal keys keep the load order of the mods.
    sections.sort(key=lambda s: (s["order"], s["depth"]))
    return sections


def _add_memory_sections(ctx: TurnContext, sections: list[dict[str, Any]]) -> None:
    """``rag`` / ``context`` sections form the [MEMORY] block of the prompt (one line =
    one memory). Done before the prompt is built, which reads that block."""
    ctx.memory_lines = [
        line.strip()
        for sec in sections if sec["position"] in ("rag", "context")
        for line in sec["text"].splitlines() if line.strip()
    ]


def _insert_after_lore(content: str, text: str) -> str:
    """Insert ``text`` right after the Lore Book / World Lore block (M6).

    Locates the first post-lore section header emitted by ``build_narrative_prompt``
    and inserts before it; falls back to inserting before the ``~~~json`` schema
    block when none of those headers are present.
    """
    post_lore_markers = (
        "\n\nCHARACTER BACKGROUND:",
        "\n\nSTORY SETUP",
        "\n\nDEFINED STATS",
        "\n\nCURRENT STATE:",
        "\n\nLOCATION:",
        "\n\nWORLD EVENTS TRIGGERED:",
    )
    earliest = -1
    for marker in post_lore_markers:
        idx = content.find(marker)
        if idx != -1 and (earliest == -1 or idx < earliest):
            earliest = idx
    if earliest != -1:
        return f"{content[:earliest].rstrip()}\n\n{text}{content[earliest:]}"
    idx = content.find("~~~json")
    if idx != -1:
        prefix_idx = content.rfind("At the end of your response", 0, idx)
        if prefix_idx == -1:
            prefix_idx = content.rfind("You MUST end your response", 0, idx)
        split_at = prefix_idx if prefix_idx != -1 else idx
        return f"{content[:split_at].rstrip()}\n\n{text}\n\n{content[split_at:].lstrip()}"
    return f"{content}\n\n{text}"


def _apply_prompt_sections(ctx: TurnContext, sections: list[dict[str, Any]]) -> None:
    """Insert the other sections into the assembled messages."""
    pre_history_offset = 1
    in_chat_sections: list[dict[str, Any]] = []
    messages = ctx.prompt_messages
    for sec in sections:
        pos, text = sec["position"], sec["text"]
        if pos == "after_lore" and messages:
            messages[0]["content"] = _insert_after_lore(messages[0]["content"], text)
        elif pos in ("system", "after_system") and messages:
            content = messages[0]["content"]
            # If the system prompt ends with the tool-call schema instruction (~~~json ... ~~~),
            # insert the section BEFORE the schema instruction block so the prompt keeps its intended structure.
            idx = content.find("~~~json")
            if idx != -1:
                prefix_idx = content.rfind("At the end of your response", 0, idx)
                if prefix_idx == -1:
                    prefix_idx = content.rfind("You MUST end your response", 0, idx)
                split_at = prefix_idx if prefix_idx != -1 else idx
                messages[0]["content"] = f"{content[:split_at].rstrip()}\n\n{text}\n\n{content[split_at:].lstrip()}"
            else:
                messages[0]["content"] += f"\n\n{text}"
        elif pos == "before_system" and messages:
            messages[0]["content"] = f"{text}\n\n" + messages[0]["content"]
        elif pos == "pre_history" and messages:
            messages.insert(pre_history_offset, {"role": "system", "content": text})
            pre_history_offset += 1
        elif pos == "post_history" and messages:
            user_idx = None
            for i in range(len(messages) - 1, -1, -1):
                if messages[i].get("role") == "user":
                    user_idx = i
                    break
            target_idx = user_idx if user_idx is not None else len(messages)
            messages.insert(target_idx, {"role": "system", "content": text})
        elif pos == "user" and len(messages) > 1:
            target_msg = None
            for m in reversed(messages):
                if m.get("role") == "user":
                    target_msg = m
                    break
            if target_msg is not None:
                target_msg["content"] += f"\n\n{text}"
            else:
                messages[-1]["content"] += f"\n\n{text}"
        elif pos == "in_chat" and messages:
            in_chat_sections.append(sec)

    # Apply in_chat sections against the original message boundary count (base_len)
    # in descending depth order so earlier insertions never shift later depths.
    if in_chat_sections and messages:
        base_len = len(messages)
        indexed = sorted(
            enumerate(in_chat_sections),
            key=lambda pair: (-max(0, pair[1]["depth"]), pair[0]),
        )
        inserted_so_far = 0
        for _orig_idx, sec in indexed:
            idx = max(1, base_len - max(0, sec["depth"])) + inserted_so_far
            messages.insert(idx, {"role": "system", "content": sec["text"]})
            inserted_so_far += 1


def build_dynamic_tool_call_schema(mod_ctx: ModContext) -> str:
    """Build the JSON tool call schema instructions dynamically based on registered output fields (M5).

    If an output field is not registered (e.g. inventory_changes when axiom.inventory is disabled),
    it is not requested in the prompt, saving tokens and keeping turns hermetic.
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
                    schema = contrib.get("schema", 0)
                    # Validate JSON serializability per-mod so a faulty schema disables only this mod.
                    _json.dumps(schema)
                    instr = contrib.get("instruction") or contrib.get("description")
                    contributed_fields[fname] = schema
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

    json_obj["narrative_events"] = ["event_id"]
    json_obj["scene_pace"] = "deliberate"
    json_obj["game_state_tag"] = "exploration"

    rules_str = "\n".join(rules)
    import json as _json
    json_str = _json.dumps(json_obj, indent=2)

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


def on_execute_step(step_context: KernelStepContext, mod_ctx: ModContext) -> None:
    """Hook: axiom.kernel:execute_step.

    Main entry point for turn orchestration called by Session.
    """
    from axiom.kernel.patcher import step_patch_freeze

    with step_patch_freeze():
        _execute_step_locked(step_context, mod_ctx)


def _execute_step_locked(step_context: KernelStepContext, mod_ctx: ModContext) -> None:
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
        history=list(history),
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
    )
    ctx.llm_is_explicit = bool(getattr(session, "_llm_is_explicit", step_context.llm is not None))
    faulted_before = set(mod_ctx.get_faulted_mods())

    # Step 1: Context Gathering (fires axiom.step:gather_context once)
    engine.step_1_gather_context(ctx)

    # Step 2: Prompt Building & Slot Injection
    ctx.tool_call_schema = build_dynamic_tool_call_schema(mod_ctx)
    sections = _collect_prompt_sections(ctx, mod_ctx)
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

    # Step 4: Parse Response & final_text_filter chain & output_fields routing
    engine.step_4_parse_response(ctx)
    filtered_text = mod_ctx.apply_slot_chain("axiom.turn:final_text_filter", ctx.narrative_text)
    if isinstance(filtered_text, str):
        ctx.narrative_text = filtered_text
    elif filtered_text is not None:
        ctx.narrative_text = str(filtered_text)
    _route_output_fields(ctx, mod_ctx)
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
    step_context.result = ArbitratorResult(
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
        lore_hits=ctx.lore_book_subset,
        image_path=getattr(ctx, "image_path", None),
        batch=ctx.write_batch,
        faulted_mods=faulted,
    )
    ctx.result = step_context.result


def init(ctx: ModContext) -> None:
    """Entry point for axiom.turn mod."""
    # Register the main turn execution hook (critical: its errors reach the caller).
    ctx.register_hook("axiom.kernel:execute_step", lambda step_ctx: on_execute_step(step_ctx, ctx))
    ctx.on_cleanup(_ENGINES.clear)
