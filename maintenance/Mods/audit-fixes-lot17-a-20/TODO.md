# TODO — Lots 17 à 20 (Audit code-first 2026-12-22)

## Lot 17 — Crashs critiques & fuite FD ChromaDB (TICKET-139, 140)
- [x] `axiom/kernel/llm_creator.py` : lire `resp.tool_call` (ou JSON brut) quand le backend a parsé la réponse via `parse_tool_call()`
- [x] `mods/axiom.ui.qt/ui/tabletop_hardcore.py` : remplacer `self._vector_worker` par `_vector_init_worker`/`_vector_update_worker` + utiliser `is_player_death_triggered`
- [x] `mods/axiom.ui.qt/ui/settings_dialog.py` : mapper `"claude"` → `anthropic_api_key`/`anthropic_model` dans `_test_cloud` et `_browse_models`
- [x] `axiom/memory.py`, `mods/axiom.rag/main.py`, `axiom/savestore.py`, `axiom/checkpoint.py`, `tests/conftest.py` : `VectorMemory.close()`, cache évictable/borné dans `RagService`, éviction sur `delete_save` et nettoyage entre tests (plus d'`Errno 24`)

## Lot 18 — Fausses assertions ✅, persistance, inventaire & regenerate (TICKET-131, 137, 141, 142)
- [x] `axiom/backends/universal.py` & `axiom/arbitrator.py` : ne plus écraser `temperature == 0.7` (TICKET-137)
- [x] `mods/axiom.living_memory/` (`observations.py`, `living_memory.py`, `consolidate.py`, `storage.py`) & `axiom/checkpoint.py` : `stale=0` quand `prev_statement` restaure, soft-delete réversible sur `DELETE`, vidage `_pending`/`_counters` au rewind (TICKET-102), parsing JSON backtické dans `consolidate.py`, accès sans `sqlite3.Row`
- [x] `axiom/package.py` : purger `Entities WHERE origin = 'runtime'` et `Entity_Stats` orphelins dans `_runtime_free_cache_copy` (TICKET-089)
- [x] `mods/axiom.inventory/` (`inventory.py`, `main.py`, `storage.py`) : garde `seen` dans `_subtree_height`/`format_inventory_prompt`, validation cycle/profondeur dans `replace_inventory`/`_apply_inventory_row`, résolution conteneur sur `remove`, recréation `Item_Definitions` dans `fork_item_instances`
- [x] `axiom/savestore.py` & `axiom/canonize.py` : backup SQLite sûr (`conn.backup`) au lieu de `wal_checkpoint` non vérifié + `copyfile`
- [x] `axiom/session.py` : `Session.load` résout le `.db` d'une save séparée ; `Session.fork` préserve 1-save-par-fichier
- [x] `axiom/turn_batch.py` & `axiom/events.py` : cohérence `State_Cache` (casse entités, aliases stats, `is_active=1`)
- [x] `axiom/regenerate.py` : `ctx.store.get` sans crash (read-only batch), garde d'époque + vérification retour `append_variant`, filtre JSON nu, alignement verbosité
- [x] `axiom/compile.py`, `axiom/dev.py`, `axiom/epoch.py`, `axiom/saves.py` : hash custom `output_db`, `keep_main=True` avant `replace_with_retry`, `SAVEPOINT` par mod sur `axiom.universe:*`, `epoch.set_epoch` sous `_write_lock`, atomicité `apply_correction`/`import_save_state`

## Lot 19 — Noyau, patcher, résolveur, chargeur, store & mods métier (TICKET-143)
- [x] `axiom/kernel/api.py` : ajouter `axiom.help_system:contributions` à `PUBLIC_SLOTS` + ordre SemVer pré-release
- [x] `axiom/kernel/patcher.py` : sauter les patches retirés/fautifs hors gel, verrou `_freeze_lock` sur `_SUSPENDED_*`, ne pas ré-exécuter `orig_func` si `AROUND` transforme une exception interne
- [x] `axiom/kernel/loader.py` & `resolver.py` : fautes patch en `STATE_NEXT_LAUNCH`, `is_active`/`_dependency_loaded`, `cancel_next_launch` parent check, `_can_cascade_hot` indirect + `version_spec`, priorité `[storage]` mods actifs, ordre conflits résolveur
- [x] `registry.py`, `manifest.py`, `store.py`, `mods_cmd.py`, `scaffold.py`, `tester.py`, `dev.py` : `undeclare_slot`/`minimal_chat`, `_MOD_ID_REGEX`/sections non-dict, `MOD.TOML` dans `safe_extract_zip`, `KERNEL_API` dans `mods update`, `scaffold` tiret + `activate=False`, `tester` `rglob` + `_RESERVED_NAMESPACES`, `parts` relatifs
- [x] Mods métier : `axiom.world` isolation `custom_rules` + `_resolve_entity_id(target)`, `axiom.time` re-raise `GenerationCancelled` + tie-breaker `TimelineStorage`, `axiom.illustrations` écriture temp + rename atomique dans `guarded_write`, `axiom.turn` stabilité profondeurs `in_chat`

## Lot 20 — Web sécurité/concurrence, UI Qt/Web, harnais golden, tests & docs (TICKET-135, 144)
- [x] `main_web.py` & `web/app.js` : confinement `/import`, `/import-st`, `/unpack`, `/store` (`repo`), `allow_bundled=False` sur mutantes ; 409 `TURN_BUSY` + `ACTIVE_SESSION_LOCK` ; `GenerationCancelled` → 409 ; `TURN_CANCEL` préservé ; cascade `STATE_NEXT_LAUNCH` sur `axiom.ui.web` ; sélecteur `.tab-btn`
- [x] Qt UI : `axiom.help_system` clear tooltips au teardown, `MainWindow.retranslate_ui` re-applique visibilité Aide, `ModsDialog` safe-mode & garde tour, `TabletopView` `_resume_turn_id(0)` + `hero_intent` & `turn_id <= 0` en régénération
- [x] `axiom/testing/golden_harness.py` : inventaire clé `""` + tri `children`, lignes futures orphelines à `at_turn == present`, `Observations.history`/`updated_turn_id`, registre thread-safe, `int(o)` gardé
- [x] Suite de non-régression `tests/test_audit_fixes_lot17_to_lot20.py` + 3 lots CI complets verts + alignement docs (`ETAT_REEL.md`, `TODO.md`, `PENDING.md`, `README.md`, `docs/guides/mods*.md`, `AXIOM_STATUS.md`, `maintenance/README.md`)
