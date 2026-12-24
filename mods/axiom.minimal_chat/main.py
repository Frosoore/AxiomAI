"""mods/axiom.minimal_chat/main.py

Official mod: axiom.minimal_chat
Provides a minimal conversational turn pipeline ('turn_pipeline') for when tabletop
RPG mods (axiom.world, axiom.turn...) are disabled.
"""

from __future__ import annotations

from typing import Any

from axiom.backends.base import GenerationCancelled, LLMMessage
from axiom.kernel.context import ModContext
from axiom.kernel.step_context import KernelStepContext
from axiom.turn_batch import TurnWriteBatch
from axiom.turn_result import ArbitratorResult


def _resolve_llm(step_context: KernelStepContext, mod_ctx: ModContext) -> Any:
    if step_context.llm is not None:
        return step_context.llm
    from axiom.session import resolve_llm_backend
    cfg = getattr(getattr(step_context, "session", None), "config", None)
    return resolve_llm_backend(cfg, registry=mod_ctx)


def on_execute_step(step_context: KernelStepContext, mod_ctx: ModContext) -> None:
    from axiom.kernel.patcher import step_patch_freeze

    with step_patch_freeze():
        _execute_chat_step(step_context, mod_ctx)


def _filter_kwargs(func: Any, kwargs: dict[str, Any]) -> dict[str, Any]:
    try:
        import inspect
        sig = inspect.signature(func)
        if any(p.kind == inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values()):
            return kwargs
        return {k: v for k, v in kwargs.items() if k in sig.parameters}
    except Exception:
        return kwargs


def _execute_chat_step(step_context: KernelStepContext, mod_ctx: ModContext) -> None:
    llm = _resolve_llm(step_context, mod_ctx)
    intents = dict(step_context.intents or {})
    user_text = step_context.input or " ".join(intents.values())
    player_entity_id = next(
        (aid for aid in intents if aid != step_context.hero_entity_id),
        "player",
    ) if intents else "player"

    session = step_context.session
    history_messages = step_context.history
    if history_messages is None and session is not None and hasattr(session, "_load_history"):
        history_messages = session._load_history()
    history_messages = history_messages or []

    system_prompt = (
        step_context.system_prompt
        or getattr(session, "_system_prompt", None)
        or "You are a helpful, creative AI conversation partner."
    )

    messages: list[LLMMessage] = [{"role": "system", "content": system_prompt}]
    for msg in history_messages:
        if isinstance(msg, dict):
            messages.append({"role": msg.get("role", "user"), "content": msg.get("content", "")})
        else:
            role = getattr(msg, "role", "user")
            content = getattr(msg, "content", "")
            messages.append({"role": role, "content": content})

    messages.append({"role": "user", "content": user_text})

    sampling_kwargs: dict[str, Any] = {
        "temperature": step_context.temperature,
        "top_p": step_context.top_p,
    }
    if getattr(step_context, "min_p", None) is not None:
        sampling_kwargs["min_p"] = step_context.min_p
    if getattr(step_context, "dry_multiplier", None) is not None:
        sampling_kwargs["dry_multiplier"] = step_context.dry_multiplier

    stream_cb = step_context.stream_token_callback
    full_response_parts: list[str] = []

    if stream_cb is not None and hasattr(llm, "stream_tokens"):
        try:
            call_kw = _filter_kwargs(llm.stream_tokens, sampling_kwargs)
            for chunk in llm.stream_tokens(messages, **call_kw):
                if chunk:
                    full_response_parts.append(chunk)
                    stream_cb(chunk)
        except GenerationCancelled:
            raise
        reply_text = "".join(full_response_parts)
    elif stream_cb is not None and hasattr(llm, "stream"):
        try:
            call_kw = _filter_kwargs(llm.stream, sampling_kwargs)
            for chunk in llm.stream(messages, **call_kw):
                if chunk:
                    full_response_parts.append(chunk)
                    stream_cb(chunk)
        except GenerationCancelled:
            raise
        reply_text = "".join(full_response_parts)
    elif hasattr(llm, "complete"):
        call_kw = _filter_kwargs(llm.complete, sampling_kwargs)
        resp = llm.complete(messages, **call_kw)
        raw_nt = getattr(resp, "narrative_text", None)
        if raw_nt is not None:
            reply_text = str(raw_nt)
        else:
            raw_txt = getattr(resp, "text", None)
            reply_text = str(raw_txt) if raw_txt is not None else str(resp)
        if stream_cb is not None and reply_text:
            stream_cb(reply_text)
    elif hasattr(llm, "generate"):
        call_kw = _filter_kwargs(llm.generate, sampling_kwargs)
        resp = llm.generate(messages, **call_kw)
        raw_txt = getattr(resp, "text", None)
        reply_text = str(raw_txt) if raw_txt is not None else str(resp)
        if stream_cb is not None and reply_text:
            stream_cb(reply_text)
    else:
        resp = llm(messages)
        reply_text = str(resp)

    batch = TurnWriteBatch()
    batch.stage_event(
        event_type="user_input",
        payload={"text": user_text},
        target_entity=player_entity_id,
    )
    batch.stage_event(
        event_type="narrative_text",
        payload={"variants": [reply_text], "active": 0},
        target_entity="system",
    )

    if getattr(step_context, "auto_commit", False) and getattr(step_context, "db_path", ""):
        from axiom.schema import get_connection
        with get_connection(step_context.db_path) as conn:
            batch.commit_all(conn, step_context.save_id, step_context.step)

    step_context.result = ArbitratorResult(
        narrative_text=reply_text,
        player_entity_id=player_entity_id,
        batch=batch,
        game_state_tag="dialogue",
        scene_pace="balanced",
    )
    if session is not None:
        session._last_game_state_tag = "dialogue"


def on_regenerate_step(step_context: KernelStepContext, mod_ctx: ModContext) -> None:
    """Hook: axiom.kernel:regenerate_step. New reply to the same message (free text)."""
    llm = _resolve_llm(step_context, mod_ctx)
    messages: list[LLMMessage] = [
        {
            "role": "system",
            "content": step_context.system_prompt or "You are a helpful, creative AI conversation partner.",
        },
        *(step_context.history or []),
        {"role": "user", "content": step_context.input},
    ]
    samplers = {
        name: value
        for name in ("min_p", "dry_multiplier")
        if (value := getattr(step_context, name)) is not None
    }
    max_tokens = {"short": 300, "talkative": 1200}.get(step_context.verbosity_level.lower(), 600)
    stops = ["\nUser:", "\nPlayer:", "\n[User]", "<|eot_id|>"]
    for actor_id in step_context.intents:
        stops.extend([f"\n{actor_id}:", f"\n[{actor_id}]"])
    parts: list[str] = []
    for token in llm.stream_tokens(
        messages,
        temperature=step_context.temperature,
        top_p=step_context.top_p,
        stop_sequences=stops,
        max_tokens=max_tokens,
        **_filter_kwargs(llm.stream_tokens, samplers),
    ):
        parts.append(token)
        if token and step_context.stream_token_callback is not None:
            step_context.stream_token_callback(token)
    step_context.result = "".join(parts)


def init(ctx: ModContext) -> None:
    """Entry point for axiom.minimal_chat mod."""
    ctx.register_hook("axiom.kernel:execute_step", lambda step_ctx: on_execute_step(step_ctx, ctx))
    ctx.register_hook("axiom.kernel:regenerate_step", lambda step_ctx: on_regenerate_step(step_ctx, ctx))
