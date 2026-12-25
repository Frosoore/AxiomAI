"""axiom.mini_dico — requêtes encyclopédiques du Mini-Dico (portage B4).

Logique extraite de `workers/mini_dico_worker.py` : répondre à une question de
lore **hors narration** (aucun contexte de chat, aucune stat) — RAG scopé à la
save + prompt encyclopédique + appel LLM. Zéro dépendance Qt.
"""

from __future__ import annotations

import json
import sqlite3

from axiom.backends.base import LLMBackend
from axiom.db_helpers import get_connection
from axiom.mod_data import ids_from_mods
from axiom.prompts import build_mini_dico_prompt


def known_in_play(db_path: str, save_id: str) -> list[dict]:
    """The characters and places of a game and what was learnt in it, as lore entries."""
    try:
        with get_connection(db_path) as conn:
            people = conn.execute(
                "SELECT name, description FROM Entities WHERE entity_role != 'player' AND is_active = 1 "
                "AND (origin = 'definition' OR entity_id IN (SELECT entity_id FROM State_Cache WHERE save_id = ?) "
                "OR entity_id IN (SELECT value FROM json_each(?))) ORDER BY name;",
                (save_id, json.dumps(ids_from_mods(conn, "entities"))),
            ).fetchall()
            learnt = conn.execute(
                "SELECT category, name, content FROM Session_Lore WHERE save_id = ? ORDER BY origin_turn, rowid;", (save_id,)
            ).fetchall()
            places = conn.execute("SELECT name, description FROM Locations ORDER BY name;").fetchall()
    except (sqlite3.Error, FileNotFoundError):
        return []
    latest = {str(row["name"]).strip().lower(): dict(row) for row in learnt}  # as the narrator is told
    return [{**entry, "category": "Learnt in play"} for entry in latest.values()] + [
        {"category": category, "name": row["name"], "content": row["description"]}
        for category, rows in (("Characters", people), ("Places", places))
        for row in rows if (row["description"] or "").strip()
    ]


def is_secret(entry: dict) -> bool:
    """A lore entry that the author keeps from the player until the story tells it."""
    return str(entry.get("category") or "").strip().lower() == "secret"


def answer_lore_question(
    llm: LLMBackend,
    vector_memory,
    question: str,
    save_id: str,
    lore_book: list[dict] | None = None,
    global_lore: str | None = None,
    temperature: float = 0.7,
    top_p: float = 1.0,
    rag_chunks: int = 5,
    db_path: str | None = None,
) -> str:
    """Répond à une question de lore (persona encyclopédique, zéro narration).

    Args:
        vector_memory: instance compatible `VectorMemory` (méthode `query`), ou None sans le mod de recherche.
        db_path: la partie, pour connaître aussi ses personnages et ses lieux.

    Returns:
        Le texte de réponse (jamais vide : repli explicite).
    """
    rag_results = vector_memory.query(save_id, question, k=rag_chunks) if vector_memory else []
    lore_chunks = [r["text"] for r in rag_results]

    messages = build_mini_dico_prompt(
        question,
        lore_chunks,
        lore_book=[e for e in lore_book or [] if not is_secret(e)] + (known_in_play(db_path, save_id) if db_path else []),
        global_lore=global_lore,
    )

    response = llm.complete(messages, temperature=temperature, top_p=top_p)
    return response.narrative_text or "(No answer generated.)"
