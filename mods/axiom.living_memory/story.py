"""The story so far: one text, rewritten at each pass, of what left the conversation.

The narrator only sees the last turns; facts are found by the words of the player's
message. Without this text it knows neither the plot nor the promises nobody mentions.

Each pass adds a row (``turn_id`` = last turn told), so a rewind simply finds the
previous one, and that row also says up to where the game was read.
"""

from __future__ import annotations

import json
import re

from axiom.backends.base import LLMBackend
from axiom.schema import get_connection
from mods.axiom.living_memory.tables import ensure_story_table

MAX_CHARS = 7000

_SYSTEM_PROMPT = """\
You keep the "story so far" of a role-playing game, for a narrator who has forgotten everything but the last few \
turns. You get the story so far and the turns that follow. Rewrite the whole story so far with those turns in it.

Write four parts, each with its title, in the language of the story:
1. The story: what happened, in order, from the beginning. Each event that changed something, one short sentence; the \
turns of walking, eating, looking around and small talk together make one sentence, or none. The turns that follow add \
four sentences at most: what was done, learned or decided, not who said what, nor how.
2. People: one line for each character who counts, the player excepted: who they are, alive or dead, what they did for or against the \
player, what they know, believe or were told (a false name, a secret).
3. Hidden, left, owed: where things were hidden or left and with whom, codes, passwords, what the player owes or is owed. \
Not how much money the player has, nor what they carry: the game counts it, and your count would be wrong.
4. Open: promises, deals (who asked what, in exchange for what), appointments, threats and clues not settled yet.

Exact names, places, words and numbers. What counts is not what is recent but what still has consequences: a deal of \
long ago stays, yesterday's walk goes. When a deal is kept, a thing destroyed, a mystery solved or something \
contradicted by a later turn, say how it stands now. Never invent, never guess. Output only the text.\
"""


def get_story(db_path: str, save_id: str, max_turn_id: int | None = None) -> tuple[int, str]:
    """``(last turn told, text)`` as it stood at ``max_turn_id``; ``(0, "")`` before the first pass."""
    with get_connection(db_path) as conn:
        ensure_story_table(conn)
        row = conn.execute(
            "SELECT turn_id, text FROM Story_So_Far WHERE save_id = ? AND turn_id <= ? ORDER BY turn_id DESC LIMIT 1;",
            (save_id, 2**62 if max_turn_id is None else int(max_turn_id)),
        ).fetchone()
    return (int(row[0]), str(row[1])) if row else (0, "")


def put_story(db_path: str, save_id: str, turn_id: int, text: str) -> None:
    with get_connection(db_path) as conn:
        ensure_story_table(conn)
        conn.execute("DELETE FROM Story_So_Far WHERE save_id = ? AND turn_id = ?;", (save_id, turn_id))
        conn.execute("INSERT INTO Story_So_Far (save_id, turn_id, text) VALUES (?, ?, ?);", (save_id, turn_id, text))
        conn.commit()


_RECENT = 14


def forget_story_since(db_path: str, save_id: str, turn_id: int) -> None:
    """A turn of the last ones was changed: the story goes back before it, and the conversation gives these turns
    word for word until they are told again. Further back, the story is only corrected at the next pass."""
    with get_connection(db_path) as conn:
        ensure_story_table(conn)
        conn.execute(
            "DELETE FROM Story_So_Far WHERE save_id = ? AND turn_id >= ? AND ? > "
            "(SELECT COALESCE(MAX(turn_id), 0) FROM Event_Log WHERE save_id = ?) - ?;", (save_id, turn_id, turn_id, save_id, _RECENT))
        conn.commit()


class StoryNotTold(ValueError):
    """The AI answered nothing, was cut short, or refused."""


_REFUSAL = re.compile(r"(?i)\W*(?:i['’]?m (?:sorry|unable)|i am (?:sorry|unable)|sorry,|i can(?:['’]t|not) )[^\n]{0,300}\Z")


def tell_story(
    llm: LLMBackend, story: str, turns: list[tuple[int, str]], *, player: str = "", language: str | None = None,
    rewritten: frozenset[int] = frozenset(),
) -> str:
    """The story with ``turns`` in it. Raises ``StoryNotTold`` when the AI gives nothing usable: these turns
    must be read again, not counted as told."""
    told = "\n\n".join(
        f"[Turn {t}{': the player changed this turn, it replaces what the story says of it' if t in rewritten else ''}]\n{x}"
        for t, x in turns
    )
    user = f"The player is called {player}.\n\n" if player else ""
    user += f"Story so far:\n{story or '(the game begins)'}\n\nThe turns that follow:\n{told}"
    text = _write(llm, user, language)
    if not text or (len(story) > 800 and len(text) < len(story) // 3) or (_TITLE.search(story) and not _TITLE.search(text)) \
            or _REFUSAL.match(text):
        raise StoryNotTold(f"no usable story ({len(text)} characters)")
    return shorten(llm, text, language) if len(text) > MAX_CHARS else text


#: The title of a part: a short line of its own, not a numbered item of a list.
_TITLE = re.compile(r"(?m)^(?:[#*][^\w\n]{0,5}([1-4])\s?[.)][^\n]{0,60}|([1-4])\s?[.)][^\n]{0,60}(?::[ ]*(?=\n)|(?=\n\s*\n)))")
#: Part of the text: (characters it may have, what to do with it when it has more).
_SHORTER = {
    1: (3000, "Sum up these events of a role-playing game in {n} short sentences at most, in order. Keep what still has "
              "consequences: deals, deaths, betrayals, discoveries, places reached. Leave out the dialogues, the moves, the "
              "decor and every intermediate step."),
    2: (2000, "Keep the {n} characters who count most in this role-playing game, one line of 20 words at most for each: who "
              "they are, what they did for or against the player, what they know or were told. Leave out the player and the passers-by."),
    3: (1000, "Keep the {n} lines that matter most: what is hidden and where, codes, debts. Leave out trinkets."),
    4: (1500, "Keep the {n} most important open matters of this role-playing game, one line of 25 words at most for each. "
              "Leave out what is settled, and two that say the same."),
}
_LINES = {1: 18, 2: 14, 3: 8, 4: 9}


def shorten(llm: LLMBackend, text: str, language: str | None = None) -> str:
    """The parts that are too long, summed up one by one: asked to rewrite the whole text shorter, models copy it."""
    starts, wanted = [], 1
    for found in _TITLE.finditer(text):
        if int(found[1] or found[2]) == wanted:
            starts.append(found.start())
            wanted += 1
    done = [text[:starts[0]] if starts else text]
    for number, (start, end) in enumerate(zip(starts, [*starts[1:], len(text)]), 1):
        part = text[start:end]
        most, task = _SHORTER[number]
        title, _, body = part.partition("\n")
        if len(body) > most:
            shorter = _lines(llm, body.strip(), task.format(n=_LINES[number]), language)
            if most // 8 < len(shorter) < len(body):
                part = f"{title}\n\n{shorter}\n\n"
        done.append(part)
    return "".join(done).strip()


def _lines(llm: LLMBackend, body: str, task: str, language: str | None) -> str:
    """``body`` summed up as a list. The task comes last: given a text alone, some models give it back word for word."""
    answer = llm.complete([
        {"role": "system", "content": "You sum up the notes of a role-playing game. Exact names and numbers, nothing invented."},
        {"role": "user", "content": (
            f"NOTES:\n{body}\n\nEND OF THE NOTES.\n{task}\nEach line is written anew, 170 characters at most, never copied"
            + (f", in {language}" if language else "") + '. Give ONLY this JSON object: {"lines": ["...", "..."]}')},
    ], temperature=0.3, response_format="json", max_tokens=3000)
    if getattr(answer, "finish_reason", "") == "length":
        return ""
    try:
        told = answer.tool_call or json.loads(answer.narrative_text or "")
        lines = told["lines"]
    except (ValueError, TypeError, KeyError):
        return ""
    return "\n".join(f"- {line.strip().lstrip('-•').strip()}" for line in lines if isinstance(line, str) and line.strip()) \
        if isinstance(lines, list) else ""


def _write(llm: LLMBackend, user: str, language: str | None) -> str:
    user += f"\n\n(At most {MAX_CHARS} characters in all.)"
    if language:
        user += f"\n\n(Write the story so far in {language}.)"
    answer = llm.complete(
        [{"role": "system", "content": _SYSTEM_PROMPT}, {"role": "user", "content": user}],
        temperature=0.2, max_tokens=8000,
    )
    # Cut in the middle, it would forget its end for good.
    return "" if getattr(answer, "finish_reason", "") == "length" else (answer.narrative_text or "").strip()
