"""mods/axiom.turn/data_check.py

The records of a turn, read again after the story: a narrator busy with the story forgets
its data block, or an object, a payment, the place reached. A second short request (online
AIs only: a local one has one request at a time) compares the story, already on the
screen, with the state of the game, and corrects the block before anything is recorded.
"""

from __future__ import annotations

import json
import queue
import re
import threading
import time
from typing import Any

from axiom.backends.base import GenerationCancelled, LLMMessage
from axiom.logger import logger
from axiom.textfmt import fmt_num
from mods.axiom.turn.narrative_prompt import format_stat_definitions_block

_MAX_NAMES = 40
_MAX_TOKENS = 1600
_PATIENCE = 25  # seconds: the player has read the story and waits

_RULES = """\
You keep the records of a role-playing game. You get the state of the game BEFORE this turn, the player's action, \
the story that was told, and the records its narrator proposes (often incomplete or wrong). Read the story line by \
line and give the right records: what is TRUE at its last line and was not before.

- The action is only what the player WANTS. Only the story says what happens: "I sell my rope" answered by "I could \
give you four coins for it", with nobody taking the rope nor paying yet, is an offer: no money, no object, even if the narrator's \
records count it. The same for a price asked, a deal discussed, a hand held out.
- Objects: one entry for each object that someone really takes, buys, receives, gives, puts down, hides, throws away, \
uses up, breaks or loses in this story. What a character only sees, shows, offers, pushes towards the player, mentions \
or does at a distance is not an entry, nor is scenery, nor what the player already carries and only looks at, uses or puts in a pocket. \
Bought and eaten in the same story: no object, only the money.
- An object of the list of objects keeps its exact item_id, even if the story names it otherwise ("the rope" is \
"hemp_rope"): going from one holder to another, or to a hiding place, it is a "move" of that item_id, never a new \
"add". Only an object that is in no list gets a new item_id.
- What the player hides, drops or leaves is no longer on them: "move" to the place (dest_holder_kind "location", \
dest_holder_id the exact ID of the place, container_name for the hiding place). Given to somebody: "move" to that \
entity. Thrown where nobody can get it back, eaten, burnt, used up: "remove".
- Money: an amount that really changed hands, once, as told; if the story gives no amount, a modest price for \
such a thing next to what the player owns. A purse of coins received is money, not an object.
- Place: compare the place where the player stands at the LAST line with their Location. Different: one state_change \
of Location with "value" the exact ID (the closest known place, or the wider place it is in; invent an ID only if \
none fits). The same: no entry. Another character who arrives, leaves or goes along with the player: one state_change of \
their own Location, the same way.
- Other stats: read what each one means. When the story does what its description tells (a proof found, a repair done, a \
kindness seen by the town), it goes up or down by a fair step, 3 to 15 of 100; else no entry.
- Body: a wound, a blow received, a fall, poison, exhaustion lower the health of the one who suffers it (a scratch 1-5, \
a real wound 10-25, a grave one 30-60, of 100); care or a real rest give some back. Pain already counted before is not counted again.
- The state given is right. When the story only counts, names or describes what the player owns or how they feel, and \
gets it wrong, that is a mistake of the story: no entry.
- An attempt that fails, a promise, a plan, a memory, a lie change nothing.
- Never the same thing twice. "delta" for what goes up or down, "value" for what is set, never both. Exact names \
of stats, exact IDs. A free text value (a mood) is written in the language of the story, one of a fixed list as in the list. What the narrator proposes and the story confirms stays as it is.\
"""

_REQUEST = (
    "[DATA BLOCK] The story above is final. {draft}\n"
    'First fill in "seen", from the story alone: "stands", in a few words, where the player is at the last line; "place", '
    'the ID for it: the one now recorded ({place}) only if they never left it or came back; if they went, slept or hid somewhere '
    'that is not in the list (a boarding house, a shed, a ship), the closest or wider place of the list, else a new ID; "objects", who took, gave, left or used up what; "money", how many units were paid or received, as done in the story and not only offered, always with a number ("a few coins" for a meal is 2); "body", who '
    'was hurt or healed (empty when nothing); {questions}"changed", the ones of "objects", "money", "body" that this story really '
    "changed: not what is offered, asked, refused, remembered or shown. Then the records of EVERYTHING said there: an entry in inventory_changes "
    "for each object, one in state_changes for the money, the place, the body. Give ONLY this JSON object: {shape}"
)


def wanted(config: Any) -> bool:
    """With an online AI only: a local one would make the player wait."""
    from axiom.config import uses_online_ai
    from axiom.options import option_value
    return uses_online_ai(config) and bool(option_value("axiom.turn:second_reading", True))


def _state(ctx: Any) -> str:
    """The state before the turn, short: who is here with their stats, objects, places."""
    lines = ["CHARACTERS HERE:"]
    here = [eid for eid in ctx.relevant_stats if ctx.id_to_type.get(eid) not in ("world", "faction")]
    for eid in here:
        stats = ", ".join(f"{k} {fmt_num(v)}" for k, v in ctx.relevant_stats[eid].items() if not str(k).startswith("__"))
        who = " = the player" if eid == ctx.player_entity_id else ""
        lines.append(f"- {ctx.id_to_name.get(eid, eid)} (entity_id: {eid}{who}): {stats}")
    others = [f"{name} ({eid})" for eid, name in ctx.id_to_name.items() if eid not in here][:_MAX_NAMES]
    if others:
        lines.append(f"Other characters: {', '.join(others)}")
    stats = format_stat_definitions_block(ctx.stat_definitions)
    if stats:
        lines.append(f"\n{stats}")
        author = _about_stats(ctx)
        if author:
            lines.append(f"\nWHAT THE AUTHOR OF THIS WORLD SAYS OF THEM:\n{author}")
    place = ctx.spatial_context or {}
    now = _place(ctx)
    if now:
        lines.append(f"\nPLACES (ID: name). The player's Location is {now} ({place.get('breadcrumb', now)}).")
        lines += [f"- {n['location_id']}: {n['name']}"
                  for n in [*(place.get("neighbors") or []), *(place.get("known_places") or [])]]
    return "\n".join([*lines, *(f"\n{text}" for text in ctx.check_sections)])


def _about_stats(ctx: Any) -> str:
    """The paragraphs of the world's instructions that say how its numbers move."""
    names = [str(d.get("name")) for d in ctx.stat_definitions.values() if d.get("name")]
    said = [p.strip() for p in str(getattr(ctx, "universe_system_prompt", "") or "").split("\n")]
    return "\n".join(p for p in said if any(re.search(rf"\b{re.escape(n)}\b", p) for n in names) and re.search(r"\d", p))[:2000]


def _options(ctx: Any) -> dict[str, dict[str, Any]]:
    """{field: {"ask": (key, question), "only_adds": bool}}, as the mods want their fields read again."""
    return getattr(ctx, "check_options", None) or {}


def _place(ctx: Any) -> str:
    return str(ctx.all_stats.get(ctx.player_entity_id, {}).get("Location") or "")


def _settle_place(ctx: Any, records: dict[str, Any], seen: str) -> None:
    """One entry for the place of the player, only if it changes: a known one read in the
    story counts even when the records forget it."""
    changes = records.get("state_changes")
    if not isinstance(changes, list):
        return
    now = _place(ctx)
    player = {"player", ctx.player_entity_id.lower(), str(ctx.id_to_name.get(ctx.player_entity_id)).lower()}
    said = [c for c in changes if isinstance(c, dict) and str(c.get("stat_key")).lower() == "location"
            and str(c.get("entity_id")).lower() in player]
    known = {n["location_id"] for key in ("neighbors", "known_places") for n in (ctx.spatial_context or {}).get(key) or []}
    if not said and seen in known and seen != now:
        changes.append({"entity_id": ctx.player_entity_id, "stat_key": "Location", "value": seen})
    for change in said:
        if now and change.get("value") == now:
            changes.remove(change)


def _last_story(ctx: Any) -> str:
    told = [m["content"] for m in ctx.history if m.get("role") == "assistant"]
    return told[-1].split("~~~")[0].strip()[-600:] if told else ""


def build_check_prompt(ctx: Any, draft: dict[str, Any] | None) -> list[LLMMessage]:
    before = _last_story(ctx)
    said = "\n".join(f"{ctx.id_to_name.get(eid, eid)}: {text}" for eid, text in ctx.intents.items()) or ctx.user_input
    user = _state(ctx)
    if before:
        user += f"\n\nEND OF THE STORY BEFORE (already recorded):\n…{before}"
    user += f"\n\nACTION OF THIS TURN:\n{said}\n\nTell the story of this turn."
    fields = ctx.check_schema if draft is not None else ctx.tool_call_schema
    proposed = (
        f"Its narrator proposes: {json.dumps({k: draft[k] for k in ctx.checked_fields if k in draft}, ensure_ascii=False)}"
        if draft is not None else "Its narrator gave no records."
    )
    asked = [(o["ask"][0], o["ask"][1]) for o in _options(ctx).values() if o.get("ask")]
    more = "".join(f'"{key}": "...", ' for key, _question in asked)
    seen = f'"seen": {{"stands": "...", "place": "...", "objects": "...", "money": "...", "body": "...", {more}"changed": []}}'
    names = ctx.checked_fields if draft is not None else ["every field of the block described above"]
    shape = f"{{{seen}, {', '.join(names)}}}, each field as described in your instructions"
    return [
        {"role": "system", "content": f"{_RULES}\n\n{fields}"},
        {"role": "user", "content": user},
        {"role": "assistant", "content": ctx.narrative_text},
        {"role": "user", "content": _REQUEST.format(
            draft=proposed, place=_place(ctx) or "none", shape=shape,
            questions="".join(f'"{key}", {question}; ' for key, question in asked))},
    ]


def _in_time(llm: Any, messages: list[LLMMessage]) -> Any:
    """The answer, or an error when it is late or the player gives up: the story is already
    told, neither may lose it."""
    done: queue.SimpleQueue = queue.SimpleQueue()

    def ask() -> None:
        try:
            done.put((llm.complete(messages, temperature=0.1, response_format="json", max_tokens=_MAX_TOKENS), None))
        except BaseException as err:
            done.put((None, err))

    threading.Thread(target=ask, daemon=True, name="axiom-records").start()
    until = time.monotonic() + _PATIENCE
    while True:
        try:
            answer, err = done.get(timeout=0.1)
        except queue.Empty:
            cancel = getattr(llm, "cancel_event", None)
            if cancel is not None and cancel.is_set():
                raise TimeoutError("the player stopped the turn") from None
            if time.monotonic() > until:
                raise TimeoutError(f"no answer after {_PATIENCE} s") from None
            continue
        if err is not None:
            raise err
        return answer


def check_data_block(llm: Any, ctx: Any, draft: dict[str, Any] | None) -> dict[str, Any]:
    """The records of the turn: ``draft`` corrected, or as it is when the request fails."""
    try:
        found = _in_time(llm, build_check_prompt(ctx, draft)).tool_call
    except (Exception, GenerationCancelled) as err:
        logger.warning("[axiom.turn] The records of the turn could not be read again: %s", err)
        found = None
    if not isinstance(found, dict):
        if draft is None:  # nothing at all is known of this turn: asked with the next one
            ctx.queue_data_error("it was missing: say now what your previous answer changed, objects, money, place, wounds")
        logger.info("[axiom.turn] The records of the turn were read again: no answer")
        return draft or {}
    seen = found.pop("seen", None)
    seen = seen if isinstance(seen, dict) else {}
    _settle_place(ctx, found, str(seen.get("place") or ""))
    if draft is None:
        return found
    changed = seen.get("changed")
    for field, told in (("inventory_changes", ("objects",)), ("state_changes", ("money", "body"))):
        # Small models say it, then forget to write it down.
        if field in found and not found[field] and draft.get(field) and isinstance(changed, list) and {*told} & {*map(str, changed)}:
            del found[field]
    kept = {
        k: v for k, v in found.items()
        if k in ctx.checked_fields and v not in (None, "", "...") and (isinstance(v, list) or not isinstance(draft.get(k), list))
    }
    for field, options in _options(ctx).items():
        first, then = draft.get(field), kept.get(field)
        if options.get("only_adds") and isinstance(first, list) and isinstance(then, list):
            kept[field] = first + [e for e in then if e not in first]  # the handler of the field takes the first of two
    return {**draft, **kept}
