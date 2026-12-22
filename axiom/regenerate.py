"""axiom.regenerate — regenerating a narrative variant.

Replays turn `turn_id` with the same player message to produce a **new
variant** of the narrative text (without re-evaluating rules or stats), then
appends it to the turn's multiverse payload in the `Event_Log`
(`{"active": idx, "variants": [...]}`).

Zero Qt dependency. Streaming is surfaced through the `on_token` callback.
"""

from __future__ import annotations

import json
import re
import sqlite3
from typing import Any, Callable

from axiom.backends.base import LLMBackend
from axiom.prompts import (
    DEFAULT_VERBOSITY_LEVEL,
    NARRATIVE_TOOL_CALL_SCHEMA,
    build_narrative_prompt,
)
from axiom.logger import logger
from axiom.schema import get_connection
from axiom.kernel.patcher import patchable

# Replaces the state-change JSON instructions of the turn prompt: a variant is
# prose only (no rule or stat is re-evaluated).
_VARIANT_INSTRUCTION = (
    "You are generating a new variant. Do NOT output any JSON tool calls: "
    "write prose only, no code fence, JSON block or tool call."
)

# A trailing JSON block, fenced (~~~json / ```json / ~~~ / ```, closed or not).
_TRAILING_FENCE = re.compile(r"\s*(?:~~~|```)(?:json)?\s*[\[{].*\Z", re.DOTALL | re.IGNORECASE)
# An unfenced trailing JSON object that looks like a tool call ({"key": ...).
_TRAILING_OBJECT = re.compile(r'\s*\{\s*"[^"\n]+"\s*:.*\Z', re.DOTALL)

# Mapping verbosité → plafond de tokens (aligné sur l'arbitrator).
_VERBOSITY_TO_TOKENS = {"short": 300, "balanced": 600, "talkative": 1200}


def _filter_kwargs(func: Any, kwargs: dict[str, Any]) -> dict[str, Any]:
    try:
        import inspect
        sig = inspect.signature(func)
        if any(p.kind == inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values()):
            return kwargs
        return {k: v for k, v in kwargs.items() if k in sig.parameters}
    except Exception:
        return kwargs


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
            if isinstance(payload, dict) and "variants" in payload:
                variants = payload.get("variants") or [""]
                active = int(payload.get("active", 0) or 0)
                if active < 0 or active >= len(variants):
                    active = 0
                text = variants[active]
            elif isinstance(payload, dict):
                text = payload.get("text", "")
            else:
                text = str(payload)
            messages.append({"role": "assistant", "content": text})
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
    llm_history = history_to_messages(history)
    if not mode:
        mode = _read_save_mode(db_path, save_id)

    if registry is None:
        from axiom.kernel.registry import get_active_registry
        registry = get_active_registry()
        if registry is None:
            from axiom.kernel.loader import get_kernel_registry
            registry = get_kernel_registry()
    if config is None:
        from axiom.config import load_config
        config = load_config()

    is_minimal = (
        registry is not None
        and registry.is_mod_active("axiom.minimal_chat")
        and not registry.is_mod_active("axiom.turn")
    )

    if is_minimal:
        prompt = [
            {"role": "system", "content": system_prompt or "You are a helpful, creative AI conversation partner."},
            *llm_history,
            {"role": "user", "content": user_message},
        ]
    else:
        rag_lines: list[str] = []
        extra_sections: list[dict[str, Any]] = []
        if registry is not None:
            class _RegenCtx:
                pass

            dctx = _RegenCtx()
            dctx.db_path = db_path
            dctx.save_id = save_id
            dctx.turn_id = turn_id
            dctx.step_id = turn_id
            dctx.user_input = user_message
            dctx.intents = {player_id: user_message}
            dctx.player_entity_id = player_id
            dctx.mode = mode
            dctx.verbosity = verbosity_level
            dctx.history = list(llm_history)
            dctx.combined_intents_text = user_message
            dctx.local_character_names = []
            dctx.rag_chunks = []
            dctx.memory_lines = []
            dctx.vector_memory = None
            dctx.all_stats = {}
            dctx.entities = []
            from axiom.turn_batch import TurnWriteBatch
            dctx.write_batch = TurnWriteBatch()

            for mod_id, contrib in registry.get_slot_entries("axiom.turn:prompt_sections"):
                try:
                    raw = contrib(dctx) if callable(contrib) else contrib
                    if isinstance(raw, dict) and callable(raw.get("builder")):
                        raw = {**raw, "text": raw["builder"](dctx)}
                        raw.pop("builder", None)
                    if raw is None:
                        continue
                    if isinstance(raw, str):
                        sec = {"position": "system", "text": raw, "order": 0, "depth": 0}
                    elif isinstance(raw, dict):
                        txt = raw.get("text") or raw.get("content") or ""
                        if not txt:
                            continue
                        sec = {
                            "position": str(raw.get("position", "system")).lower(),
                            "text": str(txt),
                            "order": int(raw.get("order", raw.get("priority", 0))),
                            "depth": int(raw.get("depth", 0)),
                        }
                    elif isinstance(raw, (tuple, list)) and len(raw) >= 2:
                        if len(raw) == 2:
                            sec = {"position": str(raw[0]).lower(), "text": str(raw[1]), "order": 0, "depth": 0}
                        elif len(raw) == 3:
                            sec = {"position": str(raw[0]).lower(), "depth": int(raw[1]), "text": str(raw[2]), "order": 0}
                        else:
                            sec = {
                                "position": str(raw[1]).lower(),
                                "depth": int(raw[2]),
                                "text": str(raw[3]),
                                "order": int(raw[4]) if len(raw) >= 5 else 0,
                            }
                    else:
                        continue
                    if sec["text"].strip():
                        if sec["position"] in ("rag", "context"):
                            rag_lines.extend(ln for ln in sec["text"].splitlines() if ln.strip())
                        else:
                            extra_sections.append(sec)
                except Exception as err:
                    if hasattr(registry, "report_fault"):
                        registry.report_fault(mod_id, "slot 'axiom.turn:prompt_sections' (regenerate)", err)

        prompt = build_narrative_prompt(
            universe_system_prompt=system_prompt,
            entity_stats_block="",  # pas de stats : on ne réévalue pas les règles
            rag_chunks=rag_lines,
            history=llm_history,
            intents={player_id: user_message},
            verbosity_level=verbosity_level,
            mode=mode,
            basic_prompt=getattr(config, "basic_prompt", "") or "",
            negative_prompt=getattr(config, "negative_prompt", "") or "",
        )

        # Strip the base prompt's JSON tool-call schema BEFORE injecting mod sections
        # so mod-contributed prompt sections containing `~~~json` are never clobbered.
        for msg in prompt:
            if msg["role"] == "system":
                if NARRATIVE_TOOL_CALL_SCHEMA in msg["content"]:
                    msg["content"] = msg["content"].replace(
                        NARRATIVE_TOOL_CALL_SCHEMA, _VARIANT_INSTRUCTION
                    )
                if "You MUST end your response with a JSON block" in msg["content"]:
                    msg["content"] = msg["content"].replace(
                        "You MUST end your response with a JSON block", _VARIANT_INSTRUCTION
                    )
                if "~~~json" in msg["content"]:
                    msg["content"] = re.sub(r"~~~json.*?~~~", _VARIANT_INSTRUCTION, msg["content"], flags=re.DOTALL)

        # Apply non-RAG prompt sections in the same order as axiom.turn.
        extra_sections.sort(key=lambda s: (s["order"], s["depth"]))
        pre_history_offset = 1
        in_chat_sections: list[dict[str, Any]] = []
        for sec in extra_sections:
            pos, txt = sec["position"], sec["text"]
            if pos == "after_lore" and prompt:
                content = prompt[0]["content"]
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
                    m_idx = content.find(marker)
                    if m_idx != -1 and (earliest == -1 or m_idx < earliest):
                        earliest = m_idx
                if earliest != -1:
                    prompt[0]["content"] = f"{content[:earliest].rstrip()}\n\n{txt}{content[earliest:]}"
                else:
                    idx = content.find(_VARIANT_INSTRUCTION)
                    if idx != -1:
                        prompt[0]["content"] = f"{content[:idx].rstrip()}\n\n{txt}\n\n{content[idx:].lstrip()}"
                    else:
                        prompt[0]["content"] += f"\n\n{txt}"
            elif pos in ("system", "after_system") and prompt:
                content = prompt[0]["content"]
                idx = content.find(_VARIANT_INSTRUCTION)
                if idx != -1:
                    prompt[0]["content"] = f"{content[:idx].rstrip()}\n\n{txt}\n\n{content[idx:].lstrip()}"
                else:
                    prompt[0]["content"] += f"\n\n{txt}"
            elif pos == "before_system" and prompt:
                prompt[0]["content"] = f"{txt}\n\n" + prompt[0]["content"]
            elif pos == "pre_history" and prompt:
                prompt.insert(pre_history_offset, {"role": "system", "content": txt})
                pre_history_offset += 1
            elif pos == "post_history" and prompt:
                user_idx = next((i for i in range(len(prompt) - 1, -1, -1) if prompt[i].get("role") == "user"), len(prompt))
                prompt.insert(user_idx, {"role": "system", "content": txt})
            elif pos == "user" and len(prompt) > 1:
                target_msg = next((m for m in reversed(prompt) if m.get("role") == "user"), None)
                if target_msg is not None:
                    target_msg["content"] += f"\n\n{txt}"
                else:
                    prompt[-1]["content"] += f"\n\n{txt}"
            elif pos == "in_chat" and prompt:
                in_chat_sections.append(sec)

        if in_chat_sections and prompt:
            base_len = len(prompt)
            indexed = sorted(
                enumerate(in_chat_sections),
                key=lambda pair: (-max(0, pair[1]["depth"]), pair[0]),
            )
            inserted_so_far = 0
            for _orig_idx, sec in indexed:
                idx = max(1, base_len - max(0, sec["depth"])) + inserted_so_far
                prompt.insert(idx, {"role": "system", "content": sec["text"]})
                inserted_so_far += 1

    stops = ["\nUser:", "\nPlayer:", "\n[User]", "<|eot_id|>",
             f"\n{player_id}:", f"\n[{player_id}]"]
    max_tokens = _VERBOSITY_TO_TOKENS.get(
        verbosity_level.lower(),
        _VERBOSITY_TO_TOKENS[DEFAULT_VERBOSITY_LEVEL],
    )

    narrative_text = ""
    extra_kwargs: dict[str, Any] = {}
    if min_p is not None:
        extra_kwargs["min_p"] = min_p
    if dry_multiplier is not None:
        extra_kwargs["dry_multiplier"] = dry_multiplier

    call_kwargs = _filter_kwargs(llm.stream_tokens, extra_kwargs)

    # Suppress any trailing ~~~json / ```json (or bare ``` / ~~~ followed by JSON)
    # fence during live streaming (only in structured turn mode — minimal_chat may
    # legitimately stream JSON blocks).
    _json_fence_re = re.compile(r"(?:~~~|```)\s*(?:json\b|\r?\n\s*[\[{])", re.IGNORECASE)
    _keep_tail = 14
    stream_buf = ""
    in_fence = False

    from axiom.epoch import get_session_epoch_manager
    epoch_mgr = get_session_epoch_manager(save_id)
    captured_epoch = epoch_mgr.current

    def _emit_token(chunk: str) -> None:
        if on_token is None or not chunk:
            return
        if registry is not None and hasattr(registry, "apply_slot_chain"):
            filtered = registry.apply_slot_chain("axiom.turn:stream_filter", chunk)
            if isinstance(filtered, str):
                chunk = filtered
        if chunk:
            on_token(chunk)

    for token in llm.stream_tokens(
        prompt,
        temperature=temperature,
        top_p=top_p,
        stop_sequences=stops,
        max_tokens=max_tokens,
        **call_kwargs,
    ):
        narrative_text += token
        if on_token is None or in_fence:
            continue
        if is_minimal:
            _emit_token(token)
            continue
        if not stream_buf and "~" not in token and "`" not in token:
            _emit_token(token)
            continue
        stream_buf += token
        m_fence = _json_fence_re.search(stream_buf)
        if m_fence is not None:
            if m_fence.start() > 0:
                _emit_token(stream_buf[:m_fence.start()])
            stream_buf = ""
            in_fence = True
        elif len(stream_buf) > _keep_tail:
            emit = stream_buf[:-_keep_tail]
            stream_buf = stream_buf[-_keep_tail:]
            _emit_token(emit)

    if on_token is not None and not is_minimal and not in_fence and stream_buf:
        _emit_token(stream_buf)

    # Garde-fou : un modèle qui émet quand même un bloc JSON ne doit pas le
    # stocker dans la variante (hors minimal_chat où le texte est libre).
    if not is_minimal:
        narrative_text = strip_json_block(narrative_text)
    if registry is not None and hasattr(registry, "apply_slot_chain"):
        filtered_final = registry.apply_slot_chain("axiom.turn:final_text_filter", narrative_text)
        if isinstance(filtered_final, str):
            narrative_text = filtered_final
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


def strip_json_block(text: str) -> str:
    """Remove a trailing JSON tool-call block (fenced or bare) from narrative prose."""
    cleaned = _TRAILING_FENCE.sub("", text or "")
    cleaned = _TRAILING_OBJECT.sub("", cleaned)
    return cleaned.strip()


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

        conn.execute(
            "UPDATE Event_Log SET payload = ? WHERE save_id = ? AND turn_id = ? "
            "AND event_type = 'narrative_text';",
            (json.dumps(payload), save_id, turn_id),
        )
        conn.commit()
    return True
