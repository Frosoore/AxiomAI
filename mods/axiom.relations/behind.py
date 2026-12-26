"""What a character with a strong feeling does about the player while they are apart.

After a turn, at most one short request in the background: the one who hates (or loves) the
player most, and had the time, does ONE thing within their means. The narrator gets it from the
next turn on, to bring it back by its sign when place and moment allow; the player learns it then
and not before. Kept in the journal of the mod, as the opinions are.
"""

from __future__ import annotations

import json
from typing import Any

from axiom.epoch import get_session_epoch_manager
from axiom.kernel.context import ModContext
from axiom.logger import logger
from axiom.options import option_value
from axiom.schema import get_connection
from axiom.textfmt import guess_language

OPTION = "axiom.relations:behind"
#: In-game minutes: from the last reason to the act, between two acts of the same one, between two requests.
TIME_TO_ACT, TIME_BETWEEN, TIME_TO_ASK = 60, 1440, 360
STRONG = 20  # two wrongs, or one that is never forgotten
MOST_WAITING = 2
LATE = 3  # turns after which the narrator is pressed
FORGOTTEN = 15  # turns after which it will not come back any more

_RULES = """\
You decide what ONE character of a role-playing game has done out of the player's sight, because of what they think of the player.
- Within their means: their trade, their friends, their money, the hours they had. An innkeeper talks to her customers, sends for \
the watch, refuses credit, pays a docker; a faction closes a door, puts a price on a name.
- They know only what they saw or could be told: not where the player hides, unless somebody saw them.
- In proportion to the reasons given, and in character: revenge, a complaint, a trap, a warning to others for a wrong; a favour, \
a good word, a warning, something put aside for a kindness.
- It is DONE, not planned, and it is not the end: the player is not dead, held or ruined, loses nothing they carry, and can answer, \
flee, repair or profit from it.
- It reaches the player where they are or may soon go, through people or things: "sign" is what they will first see or hear of it \
(a person who comes, a closed door, a letter, a price, a look), without the explanation. It must still work if the player has moved a few streets away.
- Something new next to what this character did before. Nothing that contradicts the story.
- One plain sentence for each, in the language of the story. If this character would really do nothing, or is dead, held or \
unconscious: "act": "".
Give ONLY this JSON object: {"act": "...", "sign": "..."}"""


def keep_acts(state: dict[str, Any], event: dict[str, Any]) -> dict[str, Any]:
    """Reducer: {player: {"asked": minute, "of": {character: {"act", "sign", "good", "turn", "minute", "back", "before": []}}}}."""
    told = event["payload"]
    if event["type"] not in ("asked", "act", "act_back"):
        return state
    mine = state.setdefault(told["player"], {"asked": None, "of": {}})
    who = event["target"]
    if event["type"] == "asked":
        mine["asked"] = told["minute"]
    elif event["type"] == "act":
        old = mine["of"].get(who)
        before = [*old["before"], old["act"]][-3:] if old else []
        mine["of"][who] = {"act": told["act"], "sign": told["sign"], "good": told["good"], "turn": event["step"],
                           "minute": told["minute"], "back": None, "before": before}
    elif who in mine["of"]:
        mine["of"][who]["back"] = event["step"]
    return state


def waiting(acts: dict[str, Any], opinions: dict[str, Any], turn_id: int) -> dict[str, dict[str, Any]]:
    """The acts the player has not met yet. One whose reason was taken back never happened."""
    return {who: act for who, act in acts.get("of", {}).items()
            if act["back"] is None and turn_id - act["turn"] <= FORGOTTEN
            and any((w["points"] > 0) == act["good"] for w in opinions.get(who, {}).get("why", []))}


#: The names of the health in the worlds written in our languages.
_LIFE = frozenset("health hp life vitality vie santé vitalité pv leben gesundheit lebenspunkte salud vida vitalidad salute vita vitalità saúde "
                  "vitalidade здоровье жизнь 体力 生命 生命力 健康 체력 생명력 건강 生命值".split())


def _none_left(value: Any) -> bool:
    try:
        return float(str(value).replace(",", ".")) <= 0
    except ValueError:
        return False


def who_acts(opinions: dict[str, Any], acts: dict[str, Any], turn_ctx: Any) -> str | None:
    """The strongest feeling among those who are apart from the player and had the time."""
    now, turn_id = turn_ctx.new_time, turn_ctx.turn_id
    asked = acts.get("asked")
    open_ones = waiting(acts, opinions, turn_id)
    if len(open_ones) >= MOST_WAITING or (asked is not None and now - asked < TIME_TO_ASK):
        return None
    place = (turn_ctx.all_stats.get(turn_ctx.player_entity_id) or {}).get("Location")
    alone = (turn_ctx.elapsed_minutes or 0) >= 2 * TIME_TO_ACT  # a night, a long journey: even under the same roof
    with get_connection(turn_ctx.db_path) as conn:
        gone = {row[0] for row in conn.execute("SELECT entity_id FROM Entities WHERE is_active = 0;")}
    found = []
    for who, opinion in opinions.items():
        stats = turn_ctx.all_stats.get(who) or {}
        if abs(opinion["score"]) < STRONG or who in open_ones or (place and stats.get("Location") == place and not alone):
            continue
        if who in gone or any(k.lower() in _LIFE and _none_left(v) for k, v in stats.items()):
            continue
        last = acts.get("of", {}).get(who)
        if (last and now - last["minute"] < TIME_BETWEEN) or now - (opinion["why"][-1].get("minute") or 0) < TIME_TO_ACT:
            continue
        found.append((abs(opinion["score"]), who))
    return max(found)[1] if found else None


def build_prompt(turn_ctx: Any, who: str, opinion: dict[str, Any], act: dict[str, Any] | None, feeling: str) -> list[dict[str, str]]:
    from axiom.db_helpers import load_entity_meta

    about = turn_ctx.id_to_description.get(who) or ""
    meta = load_entity_meta(turn_ctx.db_path).get(who, {})
    name = turn_ctx.id_to_name.get(who) or who.replace("_", " ").title()
    player = turn_ctx.id_to_name.get(turn_ctx.player_entity_id) or "the player"
    stats = "; ".join(f"{k}: {v}" for k, v in (turn_ctx.all_stats.get(who) or {}).items() if not str(k).startswith("__"))
    place = (turn_ctx.all_stats.get(turn_ctx.player_entity_id) or {}).get("Location") or "unknown"
    hours = max(1, (turn_ctx.new_time - (opinion["why"][-1].get("minute") or 0)) // 60)
    lines = [
        f"CHARACTER: {name} ({meta.get('entity_type') or 'npc'}). {about[:900]} {stats}".strip()[:1500],
        f"{name} {feeling}. Reasons, the oldest first:",
        *(f"- {w['text']} ({'wrong' if w['points'] < 0 else 'kindness'}{', never to be forgotten' if abs(w['points']) >= 30 else ''})"
          for w in opinion["why"]),
        f"They had about {min(hours, 72)} hours.",
    ]
    if act:
        lines += ["WHAT THEY DID BEFORE:", *(f"- {text}" for text in [*act["before"], act["act"]])]
    lines += [f"The player, {player}, is now at: {place}.", f"END OF THE STORY SO FAR:\n…{turn_ctx.narrative_text.strip()[-1200:]}"]
    language = guess_language(turn_ctx.narrative_text)
    if language:
        lines.append(f"(Write \"act\" and \"sign\" in {language}.)")
    return [{"role": "system", "content": _RULES}, {"role": "user", "content": "\n".join(lines)}]


def _sentence(value: Any) -> str:
    return " ".join(value.split())[:300] if isinstance(value, str) else ""


def install(ctx: ModContext, feeling: Any) -> None:
    """``feeling(score)``: what the narrator is told of it."""
    ctx.journal.register_reducer("acts", keep_acts, {})

    def after_step(turn_ctx: Any) -> None:
        llm = getattr(turn_ctx, "llm", None)
        opinions = ctx.journal.state(turn_ctx, "opinions").get(turn_ctx.player_entity_id, {})
        if not opinions or llm is None or not option_value(OPTION, True):
            return
        player, now = turn_ctx.player_entity_id, turn_ctx.new_time
        acts = ctx.journal.state(turn_ctx, "acts").get(player, {})
        who = who_acts(opinions, acts, turn_ctx)
        if who is None:
            return
        # Written with the turn: a request that fails is not sent again at every turn.
        ctx.journal.emit(turn_ctx, "asked", {"player": player, "minute": now}, target=who)
        good = opinions[who]["score"] > 0
        messages = build_prompt(turn_ctx, who, opinions[who], acts.get("of", {}).get(who), feeling(opinions[who]["score"]))
        db_path, save_id, turn_id = turn_ctx.db_path, turn_ctx.save_id, turn_ctx.turn_id
        epoch, checker = getattr(turn_ctx, "epoch", None), getattr(turn_ctx, "epoch_checker", None)

        def work() -> None:
            try:
                answer = llm.complete(messages, temperature=0.8, response_format="json", max_tokens=600)
                told = answer.tool_call or json.loads(answer.narrative_text)
                act, sign = _sentence(told.get("act")), _sentence(told.get("sign"))
            except Exception as err:  # the game goes on without it
                logger.warning("[RELATIONS] Nothing decided for %s: %s", who, err)
                return
            if not act or not sign or ctx.should_stop():
                return
            payload = {"player": player, "act": act, "sign": sign, "good": good, "minute": now}
            with get_session_epoch_manager(save_id).guarded_write(epoch, checker) as valid:
                if valid:
                    ctx.journal.emit_at(db_path, save_id, "act", payload, step=turn_id, target=who)

        turn_ctx.write_batch.post_commit_callbacks.append(lambda: ctx.spawn_job(work, name="axiom.relations:behind"))

    ctx.register_hook("axiom.step:after_step", after_step)
    ctx.contribute_slot("axiom.options:entries", {
        "name": "behind", "title": "Friends and enemies act behind the player's back", "saves": ["requests"], "normal": True,
        "light": False, "local": False,  # a local AI does one thing at a time: the player would wait
        "loses": "Those who hate or love the player do nothing while they are away.",
    })


def told_section(open_ones: dict[str, dict[str, Any]], turn_ctx: Any) -> str:
    """For the narrator: what is on its way to the player."""
    lines = []
    for who, act in open_ones.items():
        name = turn_ctx.id_to_name.get(who) or who.replace("_", " ").title()
        late = turn_ctx.turn_id - act["turn"] > LATE
        lines.append(f"- {name} ({who}): {act['act']} First sign: {act['sign']}" + (
            " [It has waited long enough: the sign appears in THIS answer, unless the place makes it impossible.]" if late else ""))
    if getattr(turn_ctx, "is_regeneration", False):
        return "(In this answer the player meets this, by its first sign, without an explanation:\n" + "\n".join(lines) + ")"
    return (
        "(BEHIND THE PLAYER'S BACK. It is done, and the player does not know it: never say it aside, never explain it before they "
        "find out. When the place and the moment allow, its first sign happens to them, whatever they are doing; not while they are "
        "alone far from everything.\n" + "\n".join(lines) + "\n"
        "In the answer where the sign reaches the player, and only there, add to \"relations\": {\"entity_id\": the ID above, "
        "\"change\": \"came_back\", \"why\": \"the sign\"}.)"
    )
