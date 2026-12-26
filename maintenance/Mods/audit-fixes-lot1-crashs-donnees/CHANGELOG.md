# CHANGELOG — Audit Fixes Lot 1 (Crashs & corruption de données)

## 2026-11-22
- **`mods/axiom.world/main.py`** : gestion dédiée des actions `trigger_event` (plus de `stat_set` avec `stat_key=None`), lecture canonique de `delta` (repli `value`) pour `stat_change`, respect de `action.get("target")`, déduplication de signature enrichie (`target`, `event`, `delta`).
- **`mods/core.stat_dynamics/modifiers.py`** : `ModifierProcessor.tick_modifiers` collecte et supprime les modificateurs expirés (`minutes_remaining <= elapsed_minutes`) avant `UPDATE ... SET minutes_remaining = MAX(0, minutes_remaining - ?)` (fin du crash `CHECK(minutes_remaining >= 0)`).
- **`mods/axiom.cli/main.py`** : `CliPlayService.play_loop` passe `read=r` (au lieu de `read_line=r`), utilise `input` par défaut (au lieu de `sys.stdin.readline` qui refusait l'argument prompt `str`), et retourne `0`.
- **`axiom/session.py`**, **`axiom/arbitrator.py`**, **`mods/axiom.turn/main.py`**, **`mods/axiom.rag/main.py`** :
  - `apply_registered_mod_migrations` déplacé après le bootstrap du registre (`get_kernel_registry` / `bootstrap_all_mods`).
  - `Session.__init__` lie `self._vector_memory` au service `rag` (`set_vector_memory`) et passe `self._llm` à `ensure_stat_dynamics`.
  - Suppression du `from axiom import logger` masquant l'instance `logger` dans l'exception du snapshot périodique.
  - Ajout de `TurnContext.vector_memory` transmis depuis `axiom.turn`, et `exclude_chunk_type="lore"` dans le chemin `svc.query` d'`axiom.rag`.
- **`axiom/memory.py`** : invalidation de `self._bm25_cache` dans `rollback()`, `sync_lore()` et `update_turn_narrative()`.
- **`axiom/canonize.py`** & **`axiom/session.py`** : écriture d'auto-canonize protégée atomiquement par `self._epoch_manager.guarded_write(epoch)` et propagation de `origin_turn=self._turn_id` + `save_id=self._save_id` dans `Session_Lore` (rembobinable proprement).
- **`mods/axiom.living_memory/mental_models.py`** & **`recall.py`** : ajout de `import sqlite3`, purge du résumé anachronique (`summary = ''`) lors d'un rollback avant `updated_turn_id`, et filtrage des modèles `stale`/vides dans `relevant_mental_models`.
- **`axiom/savestore.py`**, **`main_web.py`**, **`axiom/cli/saves_cmd.py`** : ajout de `fork_save_separated()` (crée `save_<new_id>.db` autonome + `record_save_modpack` + purge `Mod_KV`), branché sur `/api/saves/fork` et `axiom save-fork` ; repli scan `Saves` dans `find_save_db()` ; purge `Mod_KV` dans `duplicate_save()` et `delete_save()`, et garde anti-double copie d'assets futurs dans `duplicate_save()`.
- **`mods/axiom.ui.qt/ui/tabletop_view.py`** : ajout de `import json` manquant pour le rechargement de `setup_answers`.
- **`mods/axiom.ui.qt/ui/ambiance_manager.py`** : résolution de `assets/audio/<tag>` depuis la racine du dépôt (`parents[3]`, avec repli `cwd`).
- **Vérification** : compilation `py_compile` sur les 16 fichiers modifiés + 10/10 vérifications fonctionnelles isolées passées.
