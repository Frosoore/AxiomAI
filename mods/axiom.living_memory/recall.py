"""mods/axiom.living_memory/recall.py

What the narrator is reminded of each turn in living mode, from the most synthetic
layer to the rawest (§7.8): character profiles (mental models), beliefs
(observations, tagged with their trend) and facts. Each layer favours what concerns
the characters on scene, then fills with the most recent entries, and never looks
past the current turn (a rewound turn never resurfaces a future memory).

Moved from the kernel turn (`ArbitratorEngine._fetch_relevant_*`) with the rest of
the living memory.
"""

from __future__ import annotations

import math
import re
from functools import lru_cache
from typing import Any, Callable, Iterable

from axiom.prompts import HISTORY_TURN_CAP
from axiom.retrieval.lexical import tokenize
from mods.axiom.living_memory.facts import get_facts
from mods.axiom.living_memory.mental_models import get_mental_models
from mods.axiom.living_memory.observations import get_observations
from mods.axiom.living_memory.story import get_story


#: Three letters, and found in every text (names like Léo and words like "clé" count).
_SMALL_WORDS = frozenset(
    "les des une est que qui pas sur mes tes ses mon ton son nos vos par ces ils aux ont the and you for are was not but his her its our who how "
    "all can had has him she out did los las del con por una sus der die das und ist ein mit den dem von sie ich non che per gli lui uma dos "
    "das com nao ele ela".split())
_PASSAGE = 350  # characters, about
_MOST_PASSAGES = 4


def _pick(
    items: Iterable[Any],
    limit: int,
    on_scene: list[str] | None,
    key: Callable[[Any], str],
    about_scene: Callable[[Any, set[str]], bool],
    render: Callable[[Any], str],
) -> list[str]:
    """Up to ``limit`` distinct entries: those about the scene first, then the most recent."""
    if limit <= 0:
        return []
    items = list(items)
    names = {n.strip().lower() for n in (on_scene or []) if n}
    seen: set[str] = set()
    out: list[str] = []

    def add_if(pred: Callable[[Any], bool]) -> None:
        for it in items:
            if len(out) >= limit:
                return
            k = key(it)
            if not k or k in seen or not pred(it):
                continue
            seen.add(k)
            out.append(render(it))

    if names:
        add_if(lambda it: about_scene(it, names))
    add_if(lambda it: True)
    return out


def relevant_facts(db_path: str, save_id: str, max_turn_id: int, on_scene: list[str], limit: int) -> list[str]:
    """Fact statements: those mentioning an on-scene character first, then the most recent."""
    return _pick(
        get_facts(db_path, save_id, max_turn_id=max_turn_id),
        limit, on_scene,
        key=lambda f: f.statement,
        about_scene=lambda f, names: any(str(e).strip().lower() in names for e in (f.entities or [])),
        render=lambda f: f.statement,
    )


@lru_cache(maxsize=40000)
def _words(text: str) -> frozenset[str]:
    """Words worth searching: long enough, without accents, cut so that a plural matches."""
    words = tokenize(text.replace("œ", "oe").replace("æ", "ae"))
    return frozenset(w[:6] for w in words if len(w) > 3 or not w.isascii() or (len(w) == 3 and w not in _SMALL_WORDS))


def _closest(statements: list[str], limit: int, question: str, scene: str = "") -> list[str]:
    """The statements that share words with ``question``, rarest words first; a third of the
    places go to those that share words with ``scene``, what was just told ("and him, where
    is he?" names nobody)."""
    statements = list(dict.fromkeys(x for x in statements if x))
    words = [_words(x) for x in statements]

    def ranked(text: str) -> list[str]:
        weight: dict[str, float] = {}
        for w in _words(text):
            n = sum(w in ws for ws in words)
            if n:  # squared: a name said twice in the game counts more than three common verbs
                weight[w] = math.log((len(words) + 1) / (n + 0.5)) ** 2
        # A long statement shares more words by chance.
        scored = [(sum(weight.get(w, 0) for w in ws) / math.sqrt(8 + len(ws)), -i) for i, ws in enumerate(words)]
        return [statements[-i] for score, i in sorted(scored, reverse=True) if score > 0]

    if limit <= 0 or not statements:
        return []
    asked = ranked(question)
    around = [x for x in (ranked(scene) if scene else []) if x not in asked[: limit - limit // 3]]
    first = asked[: limit - min(limit // 3, len(around))]
    return (first + around + asked[len(first):])[:limit] if around else first


def facts_about(
    db_path: str, save_id: str, max_turn_id: int, question: str, limit: int, scene: str = ""
) -> list[str]:
    """Fact statements closest to what the player just said, however old."""
    facts = get_facts(db_path, save_id, max_turn_id=max_turn_id)
    return _closest([f.statement for f in facts], limit, question, scene)


@lru_cache(maxsize=4000)
def _passages(text: str) -> tuple[str, ...]:
    """A turn cut in passages of a few sentences, whole ones."""
    out: list[str] = []
    for part in re.split(r"\n\s*\n", text):
        for sentence in re.findall(r".+?(?:[.!?…。！？]+[\"»”’)」]*(?=\s|$)|[。！？]|$)", " ".join(part.replace("*", "").split())):
            sentence = sentence.strip()
            if out and sentence and len(out[-1]) + len(sentence) < _PASSAGE:
                out[-1] += " " + sentence
            elif sentence:
                out.append(sentence[:2 * _PASSAGE])
    return tuple(out)


def passages_about(db_path: str, save_id: str, max_turn_id: int, question: str, limit: int) -> list[str]:
    """What was told and said long ago, word for word, where it is closest to what the player just said."""
    from mods.axiom.living_memory.living_memory import turns_told
    if limit <= 0 or max_turn_id < 1 or not _words(question):
        return []
    turns: dict[str, int] = {}
    for turn, said, told in turns_told(db_path, save_id, after_turn_id=-1, up_to_turn_id=max_turn_id):
        turns.update({f"[The player] {p}": turn for text in said for p in _passages(text)})
        turns.update(dict.fromkeys(_passages(told), turn))
    return [f"Told at turn {turns[p]}: {p}" for p in _closest(list(turns), limit, question)]


def relevant_beliefs(
    db_path: str, save_id: str, max_turn_id: int, on_scene: list[str], limit: int, question: str = ""
) -> list[str]:
    """Belief statements: closest to what the player said, then about an on-scene
    character, then the most recently updated."""
    beliefs = [
        o for o in get_observations(db_path, save_id, max_turn_id=max_turn_id)
        if not getattr(o, "stale", 0) and (o.statement or "").strip()
    ]
    about = _closest([o.statement for o in beliefs], (limit + 1) // 2, question)
    others = _pick(
        beliefs,
        limit, on_scene,
        key=lambda o: o.statement,
        about_scene=lambda o, names: (o.subject or "").strip().lower() in names,
        render=lambda o: o.statement,
    )
    return list(dict.fromkeys(about + others))[:limit]


def relevant_mental_models(db_path: str, save_id: str, max_turn_id: int, on_scene: list[str], limit: int) -> list[str]:
    """``Subject: summary`` profiles: on-scene characters first, then the most recently refreshed."""
    def render(m: Any) -> str:
        label = (m.subject or "").strip()
        summary = (m.summary or "").strip()
        return f"{label}: {summary}" if label else summary

    models = [
        m for m in get_mental_models(db_path, save_id, max_turn_id=max_turn_id)
        if not m.stale and (m.summary or "").strip()
    ]
    return _pick(
        models,
        limit, on_scene,
        key=lambda m: (m.summary or "").strip(),
        about_scene=lambda m, names: (m.subject or "").strip().lower() in names,
        render=render,
    )


def recall_lines(ctx: Any, cfg: Any) -> list[str]:
    """The memory lines of this turn, in the order the narrator reads them
    (profiles, beliefs, facts); nothing outside living mode."""
    from axiom.config import memory_beliefs_active, memory_mental_models_active, memory_mode_is_living

    if not memory_mode_is_living(cfg):
        return []
    db_path, save_id = ctx.db_path, ctx.save_id
    # A turn being rewritten must not know what it taught (TICKET-129).
    turn_id = getattr(ctx, "state_turn_id", ctx.turn_id)
    on_scene = list(getattr(ctx, "local_character_names", []) or [])
    limit = int(getattr(cfg, "rag_chunk_count", 5) or 0)
    if limit <= 0:
        return []
    said = getattr(ctx, "combined_intents_text", "") or ""
    history = [m for m in getattr(ctx, "history", None) or [] if m.get("role") == "assistant"]
    # The last turns are in the conversation word for word: remember what came before.
    before = max(0, ctx.turn_id - 1 - min(len(history), HISTORY_TURN_CAP))
    lines: list[str] = []
    _told, story = get_story(db_path, save_id, turn_id)
    if story:
        lines.append("The story so far (exact, never contradict it): " + " ".join(story.split()))
    if memory_mental_models_active(cfg):
        lines += [f"Profile: {s}" for s in relevant_mental_models(db_path, save_id, turn_id, on_scene, min(limit, 4))]
    if memory_beliefs_active(cfg):
        lines += [f"Belief: {s}" for s in relevant_beliefs(db_path, save_id, turn_id, on_scene, limit, said)]
    scene = str(history[-1].get("content", "")) if history else ""
    about = facts_about(db_path, save_id, before, said, 2 * limit, scene)
    if len(about) < limit:
        about += [s for s in relevant_facts(db_path, save_id, before, on_scene, limit) if s not in about]
        about = about[:limit]
    lines += [f"Known fact: {s}" for s in about]
    lines += passages_about(db_path, save_id, before, said, min(limit, _MOST_PASSAGES))
    return lines
