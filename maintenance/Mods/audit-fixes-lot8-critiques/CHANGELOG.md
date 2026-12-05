# CHANGELOG — Audit Fixes Lot 8 (Bugs CRITIQUES C1–C7)

## 2026-12-05
- **C1 (`axiom/schema.py`, `axiom/turn_batch.py`, `mods/axiom.time/chronicler.py`)** :
  - `_ClosingConnection.__exit__` exécute désormais `super().__exit__()` (commit/rollback) même à profondeur imbriquée (`depth > 0`), en différant uniquement `self.close()` à `depth == 0`.
  - `TurnWriteBatch.commit_all` garantit `conn.commit()` avant `self.committed = True` et avant d'exécuter `post_commit_callbacks`.
  - `ChroniclerEngine.run()` gère `delta` non numérique et `delta=0` + `value`, journalise les erreurs et met à jour `State_Cache` via `update_state_cache`.
- **C2 & C3 (`mods/core.stat_dynamics/main.py`)** :
  - `on_gather_context` mémorise `ctx._modifier_deltas` ; `on_arbitrate_stats` retire ces deltas (hors `stat_set` explicites du tour) avant `apply_entity_tick` pour ne plus incruster les modificateurs dans les stats de base.
  - `_arbitrate_modifiers` valide `entity_id` contre `meta.keys()` (table `Entities`) avant `INSERT INTO Active_Modifiers`.
- **C4 (`main_web.py`, `tests/test_web_server.py`, `tests/test_web_and_mods_ui.py`)** :
  - Ajout de `_is_confined_universe_path` et `_is_confined_save_db_path`, appliqués avec HTTP 403 sur `/api/creator/file` (GET/POST), `/api/creator/save`, `/api/creator/convert`, `/api/universes/delete`, `/api/universes/export` et `db_hint` sur `/api/saves/state`.
  - Migration des 5 tests Web créant leurs bases temporaires hors `get_universes_dir()` vers `get_universes_dir()` (isolé dans `tmp_path`).
- **C5 (`axiom/savestore.py`)** :
  - `unpack_save` valide `save_id` contre `[A-Za-z0-9._-]+` (interdit `..`, `/`, `\`), vérifie `is_relative_to` pour la base et les assets, vérifie la cohérence avec la table `Saves` et nettoie `save_tmp_*.db` en cas d'erreur.
- **C6 (`workers/db_tasks.py`)** :
  - `LoadFullUniverseTask` charge `Lore_Book.keywords` ; `SaveFullUniverseTask` sauvegarde/restaure `Stat_Type_Links` autour de `DELETE FROM Stat_Definitions` et préserve `Lore_Book.keywords`.
- **C7 (`mods/axiom.turn/main.py`, `README.md`, `docs/guides/mods{,.en,.fr}.md`, `maintenance/Mods/SYNTHESE_ARCHITECTURE.md`, `SYNTHESIS_ARCHITECTURE.en.md`, `tests/test_canonical_mod_example.py`)** :
  - `build_dynamic_tool_call_schema` accepte `instruction` ou `description` en repli.
  - Tous les exemples canoniques harmonisés au format dict avec `"instruction"`, et `test_canonical_mod_example.py` mis à jour + renforcé pour vérifier l'injection de l'instruction dans le prompt (6/6 verts).
