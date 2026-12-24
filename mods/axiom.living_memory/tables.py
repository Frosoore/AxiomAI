"""mods/axiom.living_memory/tables.py

SQL tables of axiom.living_memory: created or upgraded by the kernel on every database
(`create` in mod.toml), even while the mod is disabled. Every function is
idempotent and runs on the caller's transaction.
"""

from __future__ import annotations

import sqlite3

# Structured facts extracted from the narrative by the LLM in "living" memory
# mode (Hindsight-inspired who/what/when/where/why model, causal links deferred).
# Lives in the same DB as Event_Log / State_Cache, keyed by save_id + turn_id, so
# CheckpointManager.rewind deletes future facts in the same transaction as events.
_DDL_FACTS = """
CREATE TABLE IF NOT EXISTS Facts (
    fact_id     INTEGER PRIMARY KEY AUTOINCREMENT,
    save_id     TEXT NOT NULL,
    turn_id     INTEGER NOT NULL,
    fact_type   TEXT NOT NULL DEFAULT 'world',
    who         TEXT NOT NULL DEFAULT '',
    what        TEXT NOT NULL DEFAULT '',
    fact_when   TEXT NOT NULL DEFAULT '',
    fact_where  TEXT NOT NULL DEFAULT '',
    why         TEXT NOT NULL DEFAULT '',
    entities    TEXT NOT NULL DEFAULT '',
    statement   TEXT NOT NULL DEFAULT '',
    FOREIGN KEY (save_id) REFERENCES Saves(save_id) ON DELETE CASCADE
);
"""

# Consolidated beliefs ("observations", Hindsight-inspired) distilled from Facts
# by the LLM in "living" memory mode, Phase 3. A belief evolves (CREATE/UPDATE/
# DELETE) and remembers WHICH facts support it via `sources` (a JSON list of
# {fact_id, turn_id}). The turn ids are the rollback key: rewinding to turn N
# drops beliefs created after N and recomputes the proof_count of the survivors
# from their sources at turns <= N — so beliefs roll back atomically with the
# facts and events they derive from. Same DB as Facts / Event_Log.
_DDL_OBSERVATIONS = """
CREATE TABLE IF NOT EXISTS Observations (
    observation_id  INTEGER PRIMARY KEY AUTOINCREMENT,
    save_id         TEXT NOT NULL,
    subject         TEXT NOT NULL DEFAULT '',
    statement       TEXT NOT NULL,
    proof_count     INTEGER NOT NULL DEFAULT 1,
    sources         TEXT NOT NULL DEFAULT '[]',
    history         TEXT NOT NULL DEFAULT '[]',
    created_turn_id INTEGER NOT NULL DEFAULT 0,
    updated_turn_id INTEGER NOT NULL DEFAULT 0,
    stale           INTEGER NOT NULL DEFAULT 0,
    FOREIGN KEY (save_id) REFERENCES Saves(save_id) ON DELETE CASCADE
);
"""

# Mental models (Hindsight §7.8): one curated, synthetic profile per subject (a
# character, or "" for the world), sitting *above* the beliefs in the recall
# hierarchy. Regenerated periodically by the LLM from the subject's beliefs, so a
# model is always reconstructible — rollback only needs to drop models created
# after the target turn and flag the survivors stale for the next refresh. Same DB
# as Observations / Facts. ``sources`` holds the observation_ids it was built from.
_DDL_MENTAL_MODELS = """
CREATE TABLE IF NOT EXISTS Mental_Models (
    model_id        INTEGER PRIMARY KEY AUTOINCREMENT,
    save_id         TEXT NOT NULL,
    subject         TEXT NOT NULL DEFAULT '',
    summary         TEXT NOT NULL,
    sources         TEXT NOT NULL DEFAULT '[]',
    created_turn_id INTEGER NOT NULL DEFAULT 0,
    updated_turn_id INTEGER NOT NULL DEFAULT 0,
    stale           INTEGER NOT NULL DEFAULT 0,
    UNIQUE (save_id, subject),
    FOREIGN KEY (save_id) REFERENCES Saves(save_id) ON DELETE CASCADE
);
"""

# The story so far (story.py): one row per pass, the last one at or before a turn counts.
_DDL_STORY = """
CREATE TABLE IF NOT EXISTS Story_So_Far (
    story_id    INTEGER PRIMARY KEY AUTOINCREMENT,
    save_id     TEXT NOT NULL,
    turn_id     INTEGER NOT NULL,
    text        TEXT NOT NULL DEFAULT '',
    FOREIGN KEY (save_id) REFERENCES Saves(save_id) ON DELETE CASCADE
);
"""


def ensure_facts_table(conn: sqlite3.Connection) -> None:
    conn.execute(_DDL_FACTS)
    conn.execute("CREATE INDEX IF NOT EXISTS idx_facts_save_turn ON Facts(save_id, turn_id);")


def ensure_observations_table(conn: sqlite3.Connection) -> None:
    conn.execute(_DDL_OBSERVATIONS)
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_observations_save_turn ON Observations(save_id, updated_turn_id);"
    )


def ensure_mental_models_table(conn: sqlite3.Connection) -> None:
    conn.execute(_DDL_MENTAL_MODELS)
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_mental_models_save_turn ON Mental_Models(save_id, updated_turn_id);"
    )


def ensure_story_table(conn: sqlite3.Connection) -> None:
    conn.execute(_DDL_STORY)
    conn.execute("CREATE INDEX IF NOT EXISTS idx_story_save_turn ON Story_So_Far(save_id, turn_id);")
