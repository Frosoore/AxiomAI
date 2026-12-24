"""axiom.textfmt — language-neutral text formatting, engine-side.

`fmt_num` is NOT translation: it is display cleanup for numbers (avoids
"3.0" or "0.1000000001"). The engine needs it regardless of any language;
localisation itself lives on the frontend side (see `core.localization`).
"""

from __future__ import annotations

import re
import unicodedata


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
    "English": "the i you my is are and to a of in it what with do we he she her his at on this that not have me as no an for "
               "out go look take tell give ask up some him them there who where how all back from can will be if attack follow",
    "French": "je tu le la les un une des et est dans mon ma mes que qui pas pour avec sur il elle nous vous au du ce j l d de a "
              "ai en ne y moi toi te se sa son ses ou mais bonjour oui non suis vais veux cherche regarde demande prends me m qu n s t lui cette chez sors leve marche parle dors achete vois",
    "Spanish": "el la los las un una y es en mi que no por con para yo tu se lo al del me le su como estoy de a si voy busco "
               "quiero tengo hola donde",
    "German": "ich du der die das und ist nicht ein eine mit zu mein auf er sie wir es den dem im was von in an mich dir gehe "
              "nehme wo ja nein",
    "Italian": "io il lo la gli un una e di che non per con mi mio sono in del al si le ho cosa della a da vado alla ciao dove lui",
    "Portuguese": "eu o a os as um uma e de que nao para com meu minha em no na se do da ele ela por vou quero onde sim",
    "Dutch": "ik de het een en van naar is niet met op te zijn mijn wat in ga dat hij",
    "Polish": "w z na do to nie jest sie ja o co jak po ze mnie ide mam czy nim jej",
}
# Letters of a script, then those that may go with them. Kana before ideograms: Japanese has both.
_SCRIPTS = (
    ("Japanese", "[\u3040-\u30ff]", "[\u3040-\u30ff\u4e00-\u9fff]"),
    ("Korean", "[\uac00-\ud7af]", "[\uac00-\ud7af]"),
    ("Chinese", "[\u4e00-\u9fff]", "[\u4e00-\u9fff]"),
    ("Russian", "[\u0400-\u04ff]", "[\u0400-\u04ff]"),
)


def guess_language(text: str) -> str | None:
    """English name of the language of a short text, None when it cannot be told for sure."""
    letters = sum(c.isalpha() for c in text)
    for name, own, all_letters in _SCRIPTS:
        if re.search(own, text) and 2 * len(re.findall(all_letters, text)) > letters:
            return name
    plain = "".join(c for c in unicodedata.normalize("NFKD", text.lower()) if not unicodedata.combining(c))
    words = re.findall(r"[^\W\d_]+", plain)
    scores = sorted(
        ((sum(word in common.split() for word in words), name) for name, common in _COMMON_WORDS.items()),
        reverse=True,
    )
    # One shared word proves nothing: "me", "no" and "as" exist in several languages.
    return scores[0][1] if scores[0][0] >= scores[1][0] + 2 else None
