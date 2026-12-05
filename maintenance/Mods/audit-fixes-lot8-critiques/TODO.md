# TODO — Audit Fixes Lot 8 (Bugs CRITIQUES C1–C7)

- [x] **C1** : Corriger `TurnWriteBatch.commit_all` × `_ClosingConnection` afin que la transaction SQLite soit **réellement commitée** avant d'exécuter les `post_commit_callbacks` (et mettre à jour `State_Cache` dans `ChroniclerEngine.run()`).
- [x] **C2** : Corriger `mods/core.stat_dynamics/main.py` pour ne plus incruster les modificateurs temporaires dans les stats de base lors du tick (`apply_entity_tick` opère désormais sur les stats de base avant overlay `Active_Modifiers`).
- [x] **C3** : Corriger `mods/core.stat_dynamics/main.py` pour valider `entity_id` contre la vraie table `Entities` (`meta.keys()`) avant `INSERT INTO Active_Modifiers` (fin du crash FK `IntegrityError`).
- [x] **C4** : Confiner les chemins dans `main_web.py` (`/api/creator/file` GET/POST, `/api/creator/save`, `/api/creator/convert`, `/api/universes/delete`, `/api/universes/export`, `/api/saves/state` `db_hint`) dans `get_universes_dir()` / `get_saves_dir()` (HTTP 403 si hors périmètre).
- [x] **C5** : Sécuriser `savestore.unpack_save` contre le Path Traversal via `manifest.toml` (`save_id`), nettoyer `save_tmp_*.db` en cas d'erreur, et vérifier la cohérence du `save_id` dans `save.db`.
- [x] **C6** : Corriger `LoadFullUniverseTask` et `SaveFullUniverseTask` (`workers/db_tasks.py`) pour préserver `Stat_Type_Links` (malgré `ON DELETE CASCADE` sur `Stat_Definitions`) et `Lore_Book.keywords`.
- [x] **C7** : Accepter `"description"` en repli de `"instruction"` dans `mods/axiom.turn/main.py`, harmoniser l'exemple canonique dans `README.md`, `docs/guides/mods*.md` et `SYNTHESE_ARCHITECTURE*.md`, et réparer `tests/test_canonical_mod_example.py`.
- [x] **Vérification** : Reproduire et valider chaque correctif C1–C7 en environnement isolé (dont 6/6 exemples canoniques de `test_canonical_mod_example.py`).
