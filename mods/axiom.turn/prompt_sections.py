"""mods/axiom.turn/prompt_sections.py

Prompt sections contributed by mods (slot `axiom.turn:prompt_sections`): validation,
collection and insertion. Used by the turn and by the regeneration of a variant.
"""

from __future__ import annotations

from typing import Any

from axiom.backends.base import GenerationCancelled
from axiom.kernel.context import ModContext
from axiom.mod_data import DATA_FOLDERS_SLOT, read_prompts
from mods.axiom.turn.arbitrator import TurnContext


def _call_contribution(mod_ctx: ModContext, mod_id: str, where: str, func: Any, *args: Any) -> tuple[bool, Any]:
    """Call one mod contribution; on error disable that mod and go on (§6.1)."""
    turn = next((a for a in args if isinstance(a, TurnContext)), None)
    saved = turn.savepoint() if turn is not None else None
    try:
        value = func(*args)
        if turn is not None:
            turn.settle(saved, mod_id)
        return True, value
    except GenerationCancelled:
        raise
    except (Exception, SystemExit) as err:
        if turn is not None:
            turn.rollback_to(saved)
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
      ``"check": True`` (or the text to show there) if it says the state of the game: it is also shown to the second
      reading of the data block (data_check.py);
    - ``(position, text)``, ``(position, depth, text)``,
      ``(id, position, depth, text)``, ``(id, position, depth, text, order)``.
    Anything else raises :class:`PromptSectionError` with the reason.
    """
    if item is None:
        return None
    check = isinstance(item, dict) and item.get("check")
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
    return {"position": position, "depth": depth, "text": text, "order": order, **({"check": check if isinstance(check, str) else True} if check else {})}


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
    for mod_id, folder in mod_ctx.get_slot_entries(DATA_FOLDERS_SLOT):
        ok, texts = _call_contribution(mod_ctx, mod_id, "data/prompts", read_prompts, folder)
        sections += [{"position": "system", "depth": 0, "text": text, "order": 0} for text in (texts or []) if ok]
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


def _insert_before_output_instructions(content: str, text: str, tail_marker: str | None = None) -> str:
    """Insert ``text`` before the output instructions that end the system prompt.

    These instructions are the ``~~~json`` schema block of a turn, or start at
    ``tail_marker`` when the caller replaced them (regeneration: prose only).
    Appended at the end when none is found.
    """
    if tail_marker is not None:
        split_at = content.find(tail_marker)
    else:
        split_at = content.find("~~~json")
        if split_at != -1:
            prefix_idx = content.rfind("At the end of your response", 0, split_at)
            if prefix_idx == -1:
                prefix_idx = content.rfind("You MUST end your response", 0, split_at)
            split_at = prefix_idx if prefix_idx != -1 else split_at
    if split_at == -1:
        return f"{content}\n\n{text}"
    return f"{content[:split_at].rstrip()}\n\n{text}\n\n{content[split_at:].lstrip()}"


def _insert_after_lore(content: str, text: str, tail_marker: str | None = None) -> str:
    """Insert ``text`` right after the Lore Book / World Lore block (M6).

    Locates the first post-lore section header emitted by ``build_narrative_prompt``
    and inserts before it; falls back to inserting before the output instructions
    when none of those headers are present.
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
    return _insert_before_output_instructions(content, text, tail_marker)


def _apply_prompt_sections(
    ctx: TurnContext, sections: list[dict[str, Any]], tail_marker: str | None = None
) -> None:
    """Insert the other sections into the assembled messages."""
    pre_history_offset = 1
    in_chat_sections: list[dict[str, Any]] = []
    messages = ctx.prompt_messages
    if any(s["position"] == "user" for s in sections) and (again := _action_again(ctx)):
        sections = [*sections, {"position": "user", "depth": 0, "text": again, "order": 0}]
    for sec in sections:
        pos, text = sec["position"], sec["text"]
        if pos == "after_lore" and messages:
            messages[0]["content"] = _insert_after_lore(messages[0]["content"], text, tail_marker)
        elif pos in ("system", "after_system") and messages:
            messages[0]["content"] = _insert_before_output_instructions(
                messages[0]["content"], text, tail_marker
            )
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


def _action_again(ctx: TurnContext) -> str:
    """The player's action once more, for the end of their message. The notes of the mods put pages after it: "I sleep until
    morning" was then left out four times out of six, and the talk under way went on."""
    from axiom.shortcuts import shortcut_of

    action = " ".join(ctx.intents.values()).strip()
    if not action or len(ctx.intents) > 1 or ctx.hero_entity_id or shortcut_of(action):
        return ""
    if len(action) > 800:
        action = action[:800].rsplit(" ", 1)[0] + " (...)"
    return (
        f"(THE ACTION TO ANSWER, now, at the place and among the people of your last answer: {action}\n"
        "It happens, even if it leaves a talk unfinished. If the action is to sleep, to wait or to go elsewhere, nobody goes on "
        "with the talk: your FIRST sentence is already in that bed, that wait or on that way, and the rest is what the player finds after it.)"
        + _named_elsewhere(ctx, action)
    )


def _named_elsewhere(ctx: TurnContext, action: str) -> str:
    """Whom the action names and who is in another place. "I go back to Maela" was answered by the people at hand."""
    import re

    from mods.axiom.turn.arbitrator import is_hidden

    here = str((ctx.all_stats.get(ctx.player_entity_id) or {}).get("Location") or "")
    said = set(re.findall(r"\w+", action.lower()))
    away = []
    for eid, stats in ctx.all_stats.items():
        place, first = str(stats.get("Location") or ""), (re.findall(r"\w+", ctx.id_to_name.get(eid, "").lower()) or [""])
        if (place and place != here and eid != ctx.player_entity_id and ctx.id_to_type.get(eid) == "npc"
                and not is_hidden(stats) and any(len(w) > 3 and w in said for w in first)):
            away.append(f"{ctx.id_to_name[eid]} is at {place}")
    if not here or not away:
        return ""
    return (
        f"\n({'; '.join(away)}: not here. If the action is to go and see them or to speak to them, the player goes there: tell the way in "
        "a line or two, then the meeting, and set the player's Location to that place. If it only speaks OF them, nobody moves.)"
    )


def filter_final_text(mod_ctx: ModContext, text: str, ctx: TurnContext) -> str:
    """The slot axiom.turn:final_text_filter; a filter that takes two values gets the turn."""
    import inspect

    where = "slot 'axiom.turn:final_text_filter'"
    for mod_id, func in mod_ctx.get_slot_entries("axiom.turn:final_text_filter"):
        if not callable(func) or mod_id in mod_ctx.get_faulted_mods():
            continue
        try:
            inspect.signature(func).bind(text, ctx)
            args = (text, ctx)
        except (TypeError, ValueError):
            args = (text,)

        def run(*given: Any, func: Any = func) -> Any:
            value = func(*given)
            if value is not None and not isinstance(value, str):
                raise ValueError(f"a text filter returns a text, not {value!r}")
            return value and value.encode("utf-8").decode("utf-8")

        ok, value = _call_contribution(mod_ctx, mod_id, where, run, *args)
        if ok and value and value.strip():  # an empty story would leave the turn without one
            text = value
    return text
