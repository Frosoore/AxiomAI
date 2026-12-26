"""axiom.relations - what each character thinks of the player, and why.

The narrator (and the second reading of its records) says who changed their mind, how much and for
what reason; the engine keeps the sum and the reasons, and gives them back next to the player's
action. Everything is in the mod's journal: a rewind, a copy or an unticked change needs no code.
"""

from __future__ import annotations

import re
from typing import Any

from axiom.db_helpers import load_entity_meta, resolve_entity_id
from axiom.kernel.context import ModContext
from mods.axiom.relations import behind

MOD_ID = "axiom.relations"
FIELD = "relations"
POINTS = {"much_worse": -30, "worse": -10, "better": 10, "much_better": 30}
#: (from this feeling up, key of the text, what the narrator is told)
LEVELS = (
    (-101, "hates", "hates them"), (-60, "resents", "holds a grudge against them"), (-20, "wary", "is wary of them"),
    (-9, "neutral", "has no strong opinion of them"), (10, "likes", "likes them"), (30, "trusts", "trusts them"),
    (70, "devoted", "would take risks for them"),
)
_KEPT = 12  # reasons by character
_TOLD = 3
_ELSEWHERE = 4  # characters who are not here, but with a strong feeling

INSTRUCTION = (
    "what this story really changes in how a character or a faction sees the player: a promise kept or broken, help, a gift, a "
    "theft, an insult, a lie found out, a life saved, tried or done. One entry each: entity_id of the one who judges (never the player), change = "
    "\"much_worse\", \"worse\", \"better\" or \"much_better\" (much_ only for what they will never forget), why = what the player did, "
    "in a few words, in the language of the story. It must have cost or brought them something: most answers change nobody's mind, []. "
    "Listening, asking, being polite or frank, agreeing to meet, taking what they hand over, buying, joking, being seen, their own "
    "mood and what THEY tell or give the player change nothing. "
    "Never again a reason already in WHAT THEY THINK."
)


def level(score: int) -> int:
    """Index in ``LEVELS``."""
    return max(i for i, (start, _key, _told) in enumerate(LEVELS) if score >= start)


def _points(change: Any) -> int:
    """The points of a word, or of a number that a model gave instead."""
    if isinstance(change, bool) or change is None:
        return 0
    try:
        number = float(change)
        return max(-30, min(30, round(number * 10 if abs(number) <= 3 else number))) if number == number else 0
    except (TypeError, ValueError, OverflowError):
        return POINTS.get(re.sub(r"[\s-]+", "_", str(change).strip().lower()), 0)


def _words(text: str) -> set[str]:
    return {w for w in re.findall(r"\w+", text.lower()) if len(w) > 3}


def _same(one: str, other: str) -> bool:
    a, b = _words(one), _words(other)
    if not a or not b:
        return one.strip().lower() == other.strip().lower()
    return len(a & b) >= 0.6 * min(len(a), len(b))


def keep_opinions(state: dict[str, Any], event: dict[str, Any]) -> dict[str, Any]:
    """Reducer: {player: {character: {"score", "why": [{"turn", "points", "text"}]}}}."""
    told = event["payload"]
    if event["type"] != "opinion" or told.get("undone"):
        return state
    of = state.setdefault(told["player"], {}).setdefault(event["target"], {"score": 0, "why": []})
    of["score"] = max(-100, min(100, of["score"] + int(told["points"])))
    of["why"].append({"turn": event["step"], "points": int(told["points"]), "text": told["why"],
                      "minute": told.get("minute", 0)})
    if len(of["why"]) > _KEPT:  # the smallest and oldest goes first, never the last three
        of["why"].remove(min(of["why"][:-_TOLD], key=lambda w: abs(w["points"])))
    return state


def reasons(opinion: dict[str, Any]) -> list[dict[str, Any]]:
    """The strongest one, and the last ones, in the order of the story."""
    last = opinion["why"][-_TOLD:]
    best = max(opinion["why"], key=lambda w: abs(w["points"]))
    return last if best in last else [best, *last[1:]]


def _text(key: str, default: str) -> str:
    try:
        from core.localization import tr
    except ImportError:  # the engine used without the app
        return default
    return tr(key, default=default)


class RelationsService:
    """What the characters think of the player (service ``relations``)."""

    def __init__(self, ctx: ModContext) -> None:
        self._ctx = ctx

    def opinions(self, db_path: str, save_id: str, player_id: str = "player", turn_id: int | None = None) -> dict[str, Any]:
        """{entity_id: {"score": -100..100, "level": key, "why": [{"turn", "points", "text"}]}}."""
        state = self._ctx.journal.state_at(db_path, save_id, "opinions", at_step=turn_id)
        return {eid: {**o, "level": LEVELS[level(o["score"])][1]} for eid, o in state.get(player_id, {}).items()}


def init(ctx: ModContext) -> None:
    ctx.journal.register_reducer("opinions", keep_opinions, {})
    behind.install(ctx, lambda score: LEVELS[level(score)][2])
    service = RelationsService(ctx)
    ctx.register_service("relations", service)

    def on_field(value: Any, turn_ctx: Any) -> None:
        if not isinstance(value, list):
            return
        player, meta = turn_ctx.player_entity_id, load_entity_meta(turn_ctx.db_path)
        known = ctx.journal.state(turn_ctx, "opinions").get(player, {})
        coming = behind.waiting(ctx.journal.state(turn_ctx, "acts").get(player, {}), known, turn_ctx.turn_id)
        heard: set[str] = set()
        for entry in value:
            if not isinstance(entry, dict):
                continue
            points, why = _points(entry.get("change")), " ".join(str(entry.get("why") or "").split())[:160]
            who = resolve_entity_id(str(entry.get("entity_id") or ""), turn_ctx.all_stats, meta)
            if who not in meta:  # a character of this very story: the id it will be saved under
                who = re.sub(r"\W+", "_", who.lower()).strip("_")
            if str(entry.get("change")).strip().lower() == "came_back":
                if coming.pop(who, None):
                    ctx.journal.emit(turn_ctx, "act_back", {"player": player}, target=who)
                continue
            if (not points or not why or not who or who in heard or who in (player, "player")
                    or meta.get(who, {}).get("entity_type") in ("player", "world")):
                continue
            if any(old["points"] * points > 0 and abs(points) <= abs(old["points"]) and _same(why, old["text"])
                   and turn_ctx.turn_id - old["turn"] <= 5 for old in known.get(who, {}).get("why", [])):
                continue  # the narrator says it again
            heard.add(who)
            ctx.journal.emit(turn_ctx, "opinion", {"player": player, "entity_id": who, "points": points, "why": why,
                                                  "minute": turn_ctx.total_mins or 0}, target=who)

    def section(turn_ctx: Any) -> dict[str, Any] | None:
        """Next to the action, for the narrator and for the second reading."""
        opinions = ctx.journal.state(turn_ctx, "opinions").get(turn_ctx.player_entity_id, {})
        if not opinions:
            return None
        place = (turn_ctx.all_stats.get(turn_ctx.player_entity_id) or {}).get("Location")
        asked = str(getattr(turn_ctx, "combined_intents_text", "") or turn_ctx.user_input).lower()
        acts = ctx.journal.state(turn_ctx, "acts").get(turn_ctx.player_entity_id, {})
        near, far = [], []
        for who, opinion in opinions.items():
            name = turn_ctx.id_to_name.get(who) or who.replace("_", " ").title()
            here = place and (turn_ctx.all_stats.get(who) or {}).get("Location") == place
            present = here or any(len(w) > 3 and w in asked for w in name.lower().split())
            why = "; ".join(w["text"] for w in (reasons(opinion) if present else [max(opinion["why"], key=lambda w: abs(w["points"]))]))
            line = f"- {name} ({who}) {LEVELS[level(opinion['score'])][2]}: {why}"
            act = acts.get("of", {}).get(who)
            if act and act["back"] is not None and (present or turn_ctx.turn_id - act["back"] <= 5):
                line += f". Their answer, which the player has met: {act['act']}"
            if present:
                near.append(line)
            elif abs(opinion["score"]) >= 30:
                far.append((abs(opinion["score"]), line))
        lines = near + [line for _force, line in sorted(far, key=lambda f: -f[0])[:_ELSEWHERE]]
        coming = behind.waiting(acts, opinions, turn_ctx.turn_id)
        if getattr(turn_ctx, "is_regeneration", False):  # nothing is recorded: only what this turn had shown
            now = ctx.journal.state_at(turn_ctx.db_path, turn_ctx.save_id, "acts", at_step=turn_ctx.turn_id)
            now = now.get(turn_ctx.player_entity_id, {}).get("of", {})
            coming = {who: act for who, act in coming.items() if now.get(who, {}).get("back") == turn_ctx.turn_id}
        parts = [behind.told_section(coming, turn_ctx)] if coming else []
        if lines:
            parts.insert(0, (
            "(WHAT THEY THINK of the player, from what happened between them:\n" + "\n".join(lines) + "\n"
            "It shows in what they do, never as a number or a comment: a price, a secret told or kept, a favour, a refusal, a lie, "
            "somebody warned or sent. They may remember a reason aloud when it fits, not at every answer.)"))
        return {"position": "user", "check": True, "text": "\n".join(parts)} if parts else None

    def describe(conn: Any, _save_id: str, _kind: str, payload: dict[str, Any]) -> dict[str, Any]:
        return {"kind": "relation", "entity_id": payload["entity_id"], "text": f"{'♥' if payload['points'] > 0 else '✖'} {payload['why']}"}

    def notes(db_path: str, save_id: str, player_id: str) -> dict[str, dict[str, str]]:
        acts = ctx.journal.state_at(db_path, save_id, "acts").get(player_id, {}).get("of", {})
        met = {eid: f"\n→ {a['sign']}" for eid, a in acts.items() if a["back"] is not None}  # what they saw of it; the rest is a surprise
        return {eid: {
            "title": _text("relation_title", "Thinks of you"),
            "text": _text(f"relation_{o['level']}", o["level"]),
            "detail": "\n".join(f"{'+' if w['points'] > 0 else '−'} {w['text']}" for w in reversed(reasons(o))) + met.get(eid, ""),
            "tone": "good" if o["score"] >= 10 else "bad" if o["score"] <= -10 else "",
        } for eid, o in service.opinions(db_path, save_id, player_id).items()}

    ctx.contribute_slot("axiom.turn:output_fields", {
        "name": FIELD, "schema": [{"entity_id": "...", "change": "better", "why": "..."}],
        "instruction": INSTRUCTION, "handler": on_field,
        # A failed theft moves no money, but it is not forgiven: the second reading may not take it out.
        "check": {"only_adds": True, "ask": (
            "minds", "who helped, protected, cheated, robbed, insulted or betrayed by the player in this story now sees them otherwise, "
            "even if the attempt failed (empty when nobody)")},
    })
    ctx.contribute_slot("axiom.turn:prompt_sections", section)
    ctx.contribute_slot("axiom.turn:recorded_changes", {
        "events": [f"mod.{MOD_ID}.opinion"], "part": FIELD, "describe": describe, "set_counted": lambda *_a: None,
    })
    ctx.contribute_slot("axiom.world:character_notes", notes)
