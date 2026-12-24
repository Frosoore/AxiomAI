"""mods/axiom.turn/prose.py

What the narrator sees of its own past answers. Models imitate them: a phrase told twice
comes back at every turn, and a formatting slip becomes the rule.
"""

from __future__ import annotations

import re
from collections import defaultdict

_WORD = re.compile(r"[^\W\d_]+")
_BREAK = re.compile(r"[.!?…:;,\"«»“”*\n—–()。、「」！？]+")
_SENTENCE = re.compile(r"[^.!?…。！？\n]*[.!?…。！？]+[\"»”*」 ]*|[^.!?…。！？\n]+|\n+")
_SPEECH = re.compile(r'"[^"]*"|«[^»]*»|“[^”]*”|「[^」]*」')

_RECENT = 8  # answers looked at for worn phrases


def worn_phrases(texts: list[str], least: int = 3, most: int = 8) -> list[str]:
    """Phrases of 3 or 4 words found in ``least`` of the last answers (one more for 2 words),
    the most worn first."""
    seen: dict[str, set[int]] = defaultdict(set)
    for number, text in enumerate(texts[-_RECENT:]):
        for part in _BREAK.split(text):
            words = list(_WORD.finditer(part))
            for size in (4, 3, 2):
                for at in range(len(words) - size + 1):
                    group = [m.group() for m in words[at:at + size]]
                    names = group if at else group[1:]
                    if len(group[0]) < 4 or len(group[-1]) < 4 or any(w[0].isupper() for w in names):
                        continue  # little words, names of people and places
                    seen[part[words[at].start():words[at + size - 1].end()].lower()].add(number)
    found: list[str] = []
    for phrase in sorted((p for p in seen if len(seen[p]) >= least + (len(_WORD.findall(p)) == 2)), key=lambda p: (-len(seen[p]), -len(p), p)):
        if not any(phrase in other or other in phrase for other in found):
            found.append(phrase)
    return found[:most]


def last_sentence(text: str) -> str:
    sentences = [s.strip(' *\n"»”') for s in _SENTENCE.findall(text)]
    return next((s for s in reversed(sentences) if s), "")[-160:]


def without_repeats(texts: list[str]) -> list[str]:
    """The same answers, without the sentences that an older one already had."""
    told: set[tuple[str, ...]] = set()
    out = []
    for text in texts:
        kept, own = [], set()
        for sentence in _SENTENCE.findall(text):
            words = [w.lower() for w in _WORD.findall(sentence)]
            groups = {tuple(words[i:i + 3]) for i in range(len(words) - 2)} or ({tuple(words)} if words else set())
            own |= groups
            if not groups or len(groups & told) <= 0.6 * len(groups):
                kept.append(sentence)
        told |= own
        out.append(_balanced("".join(kept)) if any(_WORD.search(s) for s in kept) else text)
    return out


def _balanced(text: str) -> str:
    """Asterisks and quotes closed again in the paragraphs that lost a sentence."""
    paragraphs = []
    for part in text.split("\n"):
        for mark in "*", '"':
            if part.count(mark) % 2:
                part = part.rstrip() + mark
        if _WORD.search(part) or not part.strip():
            paragraphs.append(part)
    return re.sub(r"\n{3,}", "\n\n", "\n".join(paragraphs)).strip()


def marked(text: str) -> str:
    """Narration in *asterisks*, as the narrator is asked, where a paragraph has none."""
    def narration(part: str) -> str:
        core = part.strip()
        return part.replace(core, f"*{core}*", 1) if _WORD.search(core) else part

    lines = []
    for line in text.split("\n"):
        if "*" not in line and _WORD.search(line) and line.lstrip()[0] not in "—–-":  # a dash opens a speech
            pieces, end = [], 0
            for speech in _SPEECH.finditer(line):
                pieces += [narration(line[end:speech.start()]), speech.group()]
                end = speech.end()
            line = "".join([*pieces, narration(line[end:])])
        lines.append(line)
    return "\n".join(lines)
