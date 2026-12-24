"""axiom.textfmt — language-neutral text formatting, engine-side.

`fmt_num` is NOT translation: it is display cleanup for numbers (avoids
"3.0" or "0.1000000001"). The engine needs it regardless of any language;
localisation itself lives on the frontend side (see `core.localization`).
"""

from __future__ import annotations

import re


def fmt_num(val: object) -> str:
    """Format a number to avoid 'weird' float displays.

    Returns a string representation of the number, rounded to 2 decimal places
    if it's a float, or as an integer if it has no fractional part.
    """
    try:
        f = float(val)
        if f == int(f):
            return str(int(f))
        return f"{f:.2f}".rstrip('0').rstrip('.')
    except (ValueError, TypeError):
        return str(val)


_COMMON_WORDS = {
    "English": "the i you my is are and to a of in it what with do we he she her his at on this that not have",
    "French": "je tu le la les un une des et est dans mon ma mes que qui pas pour avec sur il elle nous vous au du ce j l d",
    "Spanish": "el la los las un una y es en mi que no por con para yo tu se lo al del me le su como estoy",
    "German": "ich du der die das und ist nicht ein eine mit zu mein auf er sie wir es den dem im was von",
    "Italian": "io il lo la gli un una e di che non per con mi mio sono in del al si le ho cosa della",
    "Portuguese": "eu o a os as um uma e de que nao para com meu minha em no na se do da ele ela por",
}
_SCRIPTS = (
    ("Japanese", "[\u3040-\u30ff]"),
    ("Korean", "[\uac00-\ud7af]"),
    ("Chinese", "[\u4e00-\u9fff]"),
    ("Russian", "[\u0400-\u04ff]"),
)


def guess_language(text: str) -> str | None:
    """English name of the language of a short text, None when it cannot be told."""
    for name, letters in _SCRIPTS:
        if re.search(letters, text):
            return name
    words = re.findall(r"[a-z]+", text.lower().replace("ã", "a"))
    scores = sorted(
        ((sum(word in common.split() for word in words), name) for name, common in _COMMON_WORDS.items()),
        reverse=True,
    )
    return scores[0][1] if scores[0][0] > scores[1][0] else None
