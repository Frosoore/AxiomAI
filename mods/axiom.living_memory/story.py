"""The story so far: one text, rewritten at each pass, of what left the conversation.

The narrator only sees the last turns; facts are found by the words of the player's
message. Without this text it knows neither the plot nor the promises nobody mentions.

Each pass adds a row (``turn_id`` = last turn told), so a rewind simply finds the
previous one, and that row also says up to where the game was read.
"""

from __future__ import annotations

from axiom.backends.base import LLMBackend
from axiom.schema import get_connection
from mods.axiom.living_memory.tables import ensure_story_table

MAX_CHARS = 7000

_SYSTEM_PROMPT = """\
You keep the "story so far" of a role-playing game, for a narrator who has forgotten everything but the last few \
turns. You get the story so far and the turns that follow. Rewrite the whole story so far with those turns in it.

Write four parts, each with its title, in the language of the story:
1. The story: what happened, in order, from the beginning. Each event that changed something, one sentence; the \
turns of walking, eating, looking around and small talk together make one sentence, or none.
2. People: one line for each character who counts: who they are, alive or dead, what they did for or against the \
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


def tell_story(
    llm: LLMBackend, story: str, turns: list[tuple[int, str]], *, player: str = "", language: str | None = None,
    rewritten: frozenset[int] = frozenset(),
) -> str:
    """The story with ``turns`` in it; the old one when the AI gives nothing."""
    told = "\n\n".join(
        f"[Turn {t}{': the player changed this turn, it replaces what the story says of it' if t in rewritten else ''}]\n{x}"
        for t, x in turns
    )
    user = f"The player is called {player}.\n\n" if player else ""
    user += f"Story so far:\n{story or '(the game begins)'}\n\nThe turns that follow:\n{told}"
    text = _write(llm, user, language)
    if len(text) > 1.4 * MAX_CHARS:  # models add more easily than they cut: ask for that alone
        shorter = _write(llm, (
            f"Story so far:\n{text}\n\nNothing new happened. Rewrite it shorter: in part 1 merge the events without "
            "consequences, in part 2 drop passers-by and keep one short line for each other, in part 3 drop trinkets, "
            "in part 4 what is settled"
        ), language)
        text = shorter if MAX_CHARS // 4 < len(shorter) < len(text) else text
    return text or story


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
