# TODO — Audit Fixes Lot 1 (Crashs & corruption de données)

Corrections ciblées issues de l'audit code-first du 2026-11-21 sur la branche `mods`.

- [x] `mods/axiom.world/main.py` : corriger l'exécution `RulesEngine` (`trigger_event` ne doit plus émettre de `stat_set` avec `stat_key=None`, `stat_change` lit `delta` avec repli `value`, respecter `action.get("target")`)
- [x] `mods/core.stat_dynamics/modifiers.py` : corriger `ModifierProcessor.tick_modifiers` (supprimer les modificateurs expirés avant `UPDATE` pour ne plus violer `CHECK(minutes_remaining >= 0)`)
- [x] `mods/axiom.cli/main.py` : corriger `CliPlayService.play_loop` (`read=r`, lecteur par défaut `input` au lieu de `sys.stdin.readline`, retourner `0`)
- [x] `axiom/session.py` + `axiom/arbitrator.py` + `mods/axiom.turn/main.py` + `mods/axiom.rag/main.py` :
  - [x] Fix `from axiom import logger` → utiliser l'instance `logger` dans `Session.resolve_tick` (snapshot périodique)
  - [x] Fix `stat_svc.ensure_stat_dynamics(self._db_path, self._llm)` (au lieu de `llm` potentiellement `None`)
  - [x] Déplacer `apply_registered_mod_migrations(self._db_path)` après `get_kernel_registry()` / `bootstrap_all_mods()` dans `Session.__init__`
  - [x] Enregistrer `self._vector_memory` auprès de `rag_svc.set_vector_memory()` dans `Session.__init__`, ajouter `vector_memory` à `TurnContext`, le transmettre depuis `axiom.turn`, et passer `exclude_chunk_type="lore"` dans `mods/axiom.rag/main.py`
- [x] `axiom/memory.py` : vider `self._bm25_cache` dans `rollback()`, `sync_lore()` et `update_turn_narrative()` après suppression de documents
- [x] `axiom/canonize.py` + `axiom/session.py` :
  - [x] Protéger l'écriture d'auto-canonize par `self._epoch_manager.guarded_write(epoch)` (verrou atomique avec `bump()`)
  - [x] Passer `origin_turn=self._turn_id` et `save_id=self._save_id` à `_insert_session_canon` (au lieu de `0` codé en dur)
- [x] `mods/axiom.living_memory/mental_models.py` + `recall.py` :
  - [x] Ajouter `import sqlite3` manquant (`NameError` ligne 321)
  - [x] Purger le résumé anachronique (`summary = ''`) lors d'un rollback/fork antérieur à `updated_turn_id` et ne pas injecter les modèles `stale`/vides dans `recall.relevant_mental_models`
- [x] `axiom/savestore.py` + `main_web.py` + `axiom/cli/saves_cmd.py` :
  - [x] Ajouter `fork_save_separated` (crée `save_<new_id>.db` autonome pour les saves séparées) et l'utiliser dans Web `/api/saves/fork` et CLI `save-fork`
  - [x] Corriger `find_save_db` (repli scan `Saves`) et nettoyer `Mod_KV` dans `duplicate_save` / `delete_save`
- [x] `mods/axiom.ui.qt/ui/tabletop_view.py` : ajouter `import json` manquant (`load_session`)
- [x] `mods/axiom.ui.qt/ui/ambiance_manager.py` : corriger le chemin `assets/audio/<tag>` (racine du projet, pas `mods/axiom.ui.qt/assets/audio`)
- [x] Vérification exécutée de chaque correctif (scripts isolés hors config utilisateur, 10/10 validés)
