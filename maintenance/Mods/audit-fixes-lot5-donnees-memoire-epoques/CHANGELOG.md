# CHANGELOG — Audit Fixes Lot 5 (Phase 0, Données, Mémoire, Époques, Saves, Regenerate)

## 2026-12-05
- **`axiom/session.py` & `mods/axiom.turn/main.py`** :
  - `epoch_checker` lié au `SessionEpochManager` capturé (et `epoch_manager.current` dans `_maybe_auto_canonize`) → fin du contournement de garde d'époque lors d'un `Session.load()`.
  - `Session.load(save_id)` réattache `self._vector_memory` et `rag_svc.set_vector_memory` sur la nouvelle save ; `Session.fork()` utilise `fork_save_separated` sur save séparée ; `Session.resolve_tick()` restaure `_turn_id`/`_intent_pool` aussi sur `BaseException` ; `_resolve_time_llm()` et `_maybe_auto_canonize()` respectent `self.config` ; `resolve_llm_backend()` consulte `get_active_registry()` avant `get_kernel_registry()`.
- **`mods/axiom.living_memory/main.py`, `living_memory.py`, `recall.py`** :
  - Respect de `memory_fact_model` / `extraction_model` via `_llm_is_explicit` + `fallback_llm` sur tous les chemins (`on_after_step`, `start_living_memory_catchup`, `run_living_memory_extract_now`).
  - Protection anti-deadlock de `self._busy` si `spawn_job` échoue et détection de `mod_ctx.cleaned_up`.
  - Filtrage `not o.stale` dans `relevant_beliefs` (`recall.py`) contre la réinjection de croyances anachroniques après rewind/fork.
- **`axiom/storage_registry.py`, `axiom/saves.py`, `axiom/savestore.py`, `axiom/checkpoint.py`, `axiom/package.py`** :
  - `_ensure_mod_storage()` synchronisé sous `_REGISTRY_LOCK` avec réinitialisation sur erreur.
  - `fork_save(..., external=True)` utilisé avec `external=False` dans `fork_save_separated` puis `execute_external_fork` après `finalize_save_container` ; suppression du double `copy_save_assets` dans `duplicate_save` ; bump d'époque + purge `Mod_KV` + suppression dossier vecteur dans `delete_save`.
  - Protection Zip Slip (`_safe_extract_axiom_zip`) dans `_unpack_v2` et `_import_v1` ; purge `Mod_Schema_Versions` et `Save_Meta` dans `_runtime_free_cache_copy`.
- **`mods/axiom.rag/*` & `mods/axiom.illustrations/*`** :
  - Partage d'instance unique via `_SERVICE_HOLDER` dans `storage.py` (fin des singletons dupliqués `axiom_mod_*` vs `mods.*`).
  - `RagService.rollback`/`fork` court-circuités sans charger ChromaDB/Torch si aucun dossier vecteur n'existe pour la save.
  - Garde d'époque ajoutée dans `axiom.illustrations` `on_after_step`.
- **`axiom/turn_batch.py`, `axiom/events.py`, `axiom/schema.py`** :
  - Normalisation insensible à la casse d'`entity_id`, résolution d'alias `Stat_Definitions` et compatibilité tuples bruts dans `_apply_events_to_state_cache` & `EventSourcer.update_state_cache` ; `validate_integrity` réensemencé avec `Entity_Stats` et `start_turn_id=-1`.
  - `apply_mod_migrations` rendu réellement transactionnel par `SAVEPOINT`.
- **`axiom/regenerate.py`** : `_RegenCtx` enrichi, support `{"builder": fn}` et `after_lore`, support `hero_intent`, garde d'index `variants`, et tampon anti-fuite de fences JSON au streaming.
- **Vérification** : 12/12 scénarios de reproduction exécutés et validés en environnement isolé hors-ligne.
