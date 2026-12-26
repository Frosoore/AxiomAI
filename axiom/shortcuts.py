"""axiom/shortcuts.py

What a player asks with a button or a command instead of an action: let the story go on,
jump to the evening or to the next morning, end the story. The text is for the narrator, in
English; the interfaces show their own words (`shortcut_of`).
"""

from __future__ import annotations

SHORTCUTS: dict[str, str] = {
    "continue": "Continue. The player does not take a new action. Advance the scene from here and narrate what happens next.",
    "evening": (
        "Skip to this evening, about 19:00. The player lets the hours go by, carefully, and does nothing important. Tell in two or "
        "three sentences how the time passed, what the others did meanwhile, then the evening: where the player is, and "
        "what happens now that asks for an answer."
    ),
    "morning": (
        "Skip to the next morning, about 07:00. The player ends the day and sleeps. Tell in two or three sentences how the night "
        "passed and what changed in it, then the morning: where the player is, and what happens now that asks for an answer."
    ),
    "ending": (
        "End the story here. Write its ending: the main thread is settled, well or badly, by what the player has really "
        "done so far, the open secrets are told, a line says what becomes of each important character, and the last "
        "image is a closing one. No new mystery, no question, nothing left to answer. It may be longer than the other answers."
    ),
}

#: Hour reached by a jump in time, on a day of 24 hours.
JUMP_HOURS = {"evening": 19, "morning": 7}


def expand(text: str) -> str:
    """"/evening" typed or sent by a button becomes what the narrator reads."""
    said = str(text or "").strip()
    return SHORTCUTS.get(said[1:].lower(), text) if said.startswith("/") else text


def shortcut_of(text: str) -> str | None:
    """The shortcut a recorded action comes from, None for the words of the player."""
    said = str(text or "").strip()
    return next((key for key, words in SHORTCUTS.items() if said == words), None)
