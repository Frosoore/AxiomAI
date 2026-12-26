"""axiom.translations — what a player reads before the first turn, in their language.

The narrator already answers in the player's language; the opening text, the setup
questions and the description of the card are written by the author. A universe may
carry them translated, one file per language (`translations/fr.toml`). Its table `[names]`
gives the names of the places, stats, objects and states ("The Galley" = "Le réfectoire"):
only shown, the game and the narrator keep the original ones.

A translation remembers the original it was made for (`made_for`): once the author
changes the original, the original is shown again.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from typing import Any

#: Universe_Meta key: `translation.fr` -> JSON of the file.
META_PREFIX = "translation."


def _mark(*texts: Any) -> str:
    raw = "\0".join(str(t).replace("\r\n", "\n").strip() for t in texts)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:12]


def _question_mark(question: Any, options: Any) -> str:
    return _mark(question, *(options or []))


def pack_translation(data: dict[str, Any], originals: dict[str, str],
                     questions: dict[str, tuple[str, list]]) -> str:
    """Content of one `translations/<language>.toml` -> the value kept in Universe_Meta.

    `originals`: name / description / first_message; `questions`: id -> (question, options).
    """
    made_for = dict(data.get("made_for") or {})
    out: dict[str, Any] = {"made_for": made_for, "questions": {}}
    for key in ("name", "description", "first_message"):
        if data.get(key):
            out[key] = str(data[key])
            made_for.setdefault(key, _mark(originals.get(key, "")))
    for qid, entry in (data.get("questions") or {}).items():
        out["questions"][qid] = {"question": str(entry.get("question", "")),
                                 "options": [str(o) for o in entry.get("options", [])]}
        made_for.setdefault(qid, _question_mark(*questions.get(qid, ("", []))))
    if data.get("names"):
        out["names"] = {str(k): str(v) for k, v in data["names"].items()}
    return json.dumps(out, ensure_ascii=False, sort_keys=True)


def _load(conn: sqlite3.Connection, language: str | None) -> dict[str, Any]:
    if language is None:
        from axiom.config import load_config
        language = getattr(load_config(), "language", "en")
    try:
        row = conn.execute("SELECT value FROM Universe_Meta WHERE key = ?;",
                           (f"{META_PREFIX}{str(language).lower()}",)).fetchone()
        data = json.loads(row[0]) if row else {}
    except (sqlite3.Error, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def translated_text(conn: sqlite3.Connection, key: str, original: str,
                    language: str | None = None) -> str:
    """`name`, `description` or `first_message` in the player's language, else the original."""
    data = _load(conn, language)
    if data.get(key) and data.get("made_for", {}).get(key) == _mark(original):
        return str(data[key])
    return original


def translated_names(db_path: str, language: str | None = None) -> dict[str, str]:
    """Original name -> name in the player's language, for those the author translated."""
    from axiom.schema import get_connection
    try:
        with get_connection(db_path) as conn:
            names = _load(conn, language).get("names")
    except (sqlite3.Error, FileNotFoundError):
        return {}
    return names if isinstance(names, dict) else {}


def translate_questions(conn: sqlite3.Connection, questions: list[dict[str, Any]],
                        language: str | None = None) -> list[dict[str, Any]]:
    """Setup questions as shown to the player (`options`: a list, or its JSON text)."""
    data = _load(conn, language)
    out = []
    for q in questions:
        raw = q.get("options")
        options = json.loads(raw or "[]") if isinstance(raw, str) else list(raw or [])
        found = data.get("questions", {}).get(q["setup_id"]) or {}
        same = data.get("made_for", {}).get(q["setup_id"]) == _question_mark(q["question"], options)
        if same and found.get("question") and len(found.get("options", [])) == len(options):
            texts = found["options"]
            q = {**q, "question": found["question"],
                 "options": json.dumps(texts, ensure_ascii=False) if isinstance(raw, str) else texts}
        out.append(q)
    return out
