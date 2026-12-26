# CHANGELOG — Audit Fixes Lot 9 (Noyau, Patcher, Créateur, Store, CLI & Persistance)

## 2026-12-05
- **Noyau & Patcher (`loader.py`, `patcher.py`, `resolver.py`, `manifest.py`, `dependencies.py`, `registry.py`, `context.py`, `kv_store.py`, `mods/__init__.py`)** :
  - Finalisation de `set_mod_order` / `set_exclusive_order` / `set_patch_mod_order` après la boucle `bootstrap_all_mods`, check `version_spec` dans `_dependency_loaded`, promotion `minimal_chat` dans `_on_fault` et `_can_cascade_hot`, normalisation casse `mod.toml` dans `_extract_archive`.
  - Prise en compte de `_SUSPENDED_RECORDS` dans `dispatch_patch` et `_make_around_chain`, verrouillage `_freeze_lock` autour des mutations de patches.
  - Filtrage par `version_spec` dans `resolver._toposort` et déduplication/propriété dans `compute_exclusive_conflicts`.
  - Validation stricte `manifest.py` (`bool`/`float` `axiom_api`, listes, règles `[provides_slots]`, `custom.table`), marqueurs PEP 508 et repli `version_satisfies` dans `dependencies.py`.
  - Pile de services réversible, `activate=False` sur `KernelRegistry`, `_still_registered` sur `invoke_hook_unguarded`, garde `cleaned_up` dans `ModContext`, zéro DDL sur lectures `kv_store` + `BEGIN IMMEDIATE` en écriture, alias `_` dans `mods/__init__.py`.
- **Outils, Store & CLI (`llm_creator.py`, `tester.py`, `scaffold.py`, `dev.py`, `store.py`, `mods_cmd.py`, `play.py`, `main_web.py`)** :
  - Contrôle `manifest.id` dans `apply_generated_mod`, retrait de `/tmp` de `/api/mods/apply`, backups thread-safe (`get_ident`), échappement TOML `scaffold.py`, reload sur suppression + `finally: cleanup()` dans `dev.py`, TTL cache + `get_app_cache_dir` + check `manifest.version` + validation `mod_id` + blocage `file://` distant dans `store.py`, `mods update` respectant l'état activé et les mods officiels, `play.py` sur `get_universes_dir()` + `try/except /rewind`.
- **Phase 0 & Persistance (`saves.py`, `events.py`, `dev.py`, `decompile.py`, `compile.py`, `session.py`, `checkpoint.py`, `savestore.py`, `config.py`, `storage_registry.py`, `schema.py`, `regenerate.py`, `arbitrator.py`)** :
  - `apply_correction(..., force_full=True)`, `rebuild_state_cache` avec `aliases`, `validate_integrity` sur `Entities.is_active = 1`.
  - Préservation des `Item_Definitions` émergents dans `refresh_definition`, `decompile_universe` filtrant `origin='definition'` et exportant `is_container`/`capacity`, clés de hooks `axiom.universe:*` harmonisées.
  - `Session.get_state_snapshot` (`neighbors`), `Session.fork(at_minute=...)`, `_maybe_auto_canonize`, `Session.load` reset complet, `_load_history` sécurisé, nettoyage complet `delete_save`/`delete_universe_saves`/`duplicate_save`, `config.py` copie défensive + invalidation cache, `storage_registry` lock & `unregister_storage`, `apply_mod_migrations` tolérant `commit()`, `regenerate.py` (streaming JSON fence, `order=0`, `stream_filter`/`final_text_filter`, `basic_prompt`/`negative_prompt`, MAJ Chroma), `arbitrator.py` (`is_active = 1`, skip RAG redondant en mode `living`).
- **Vérification** : 12/12 scénarios live Lot 9 passés.
