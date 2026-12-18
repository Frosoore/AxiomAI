# CHANGELOG — Audit code-first & correctifs Lots 12 à 15

## 2026-12-18 — Passe complète Lots 12 à 15 (après audit code-first sur `20d0226`)

### Lot 12 — Crashs directs sur HEAD (C1–C8)
- `axiom/kernel/registry.py` : `purge_mod` utilise `unregister_service(name, mod_id)` au lieu de déballer la pile `_services` en 2-tuple (évite `ValueError` à chaque désactivation/faute de mod enregistrant un service).
- `axiom/savestore.py` : ajout de `from axiom import paths` et `_SAVE_FILE_PREFIX = "save_"` ; validation des chemins d'assets avant `finalize_save_container` (avec rollback si l'écriture échoue) ; correction du `NameError` dans `delete_universe_saves`.
- `axiom/session.py` : import de `get_connection` dans `Session.load()` (qui avalait silencieusement un `NameError` et laissait `_mode` bloqué sur `"Normal"`) + réinitialisation de `_last_game_state_tag = "exploration"`.
- `mods/axiom.living_memory/living_memory.py` : import de `get_session_epoch_manager` dans `distil_turns_to_memory` (évite `NameError` sur chaque « Extract now ») et ajout de `raise_on_error: bool = False` à `_refresh_models` propagé depuis `_run_consolidation`.
- `axiom/kernel/dev.py` : remplacement de l'appel inexistant `load_manifest_from_dir(mod_dir)` par `parse_manifest_file(manifest_file)` (`axiom mod dev` réparé).
- `axiom/kernel/loader.py` : `set_patch_mod_order` conserve `effective_order` (ordre utilisateur prioritaire) au lieu d'être écrasé par `state.load_order`.

### Lot 13 — Données, Oracle Golden & Providers (C9–C11 + majeurs)
- `axiom/backends/universal.py` & `axiom/config.py` : ajout de `allow_local_samplers` (`False` pour `OPENAI_COMPAT_PROVIDERS`, stoppant l'envoi de `min_p`/`dry_*`/`trim_stop` vers OpenAI/Claude) ; rotation de clés corrigée pour `x-api-key` (Claude) ; repli `get_builtin_keys("gemini")` dans `build_llm_from_config`.
- `axiom/testing/golden_harness.py` : suppression du filtre `<= target_turn` lorsque `at_turn is None`, afin que toute ligne future orpheline après rewind/fork déclenche un vrai diff.
- `axiom/saves.py` & `axiom/events.py` : invalidation des `Snapshots` (`turn_id >= ?`) dans `apply_correction()` et normalisation des clés de snapshot via `resolve_stat_key` dans `rebuild_state_cache`.
- `axiom/savestore.py` : exposition paresseuse de `_RUNTIME_COPY` via `__getattr__` (PEP 562), `closing()` dans `create_save`, nettoyages `try/except`/`try/finally`, rejet d'archive avec table `Saves` vide dans `unpack_save`, et copie complète des illustrations dans `duplicate_save`.
- `axiom/dev.py` : remplacement du SQL codé en dur `FROM Item_Instances` par une découverte dynamique sur `get_runtime_tables()` (étanchéité noyau restaurée).
- `axiom/session.py`, `axiom/canonize.py`, `axiom/regenerate.py`, `axiom/arbitrator.py`, `mods/axiom.rag/main.py` : vérification `batch.committed` avant rollback de `_turn_id`, garde d'époque sur `last_auto_canonize`, `discard_staged_source` en `finally`, streaming `regenerate_variant` sans latence sur prose normale et sans strip JSON en `minimal_chat`, indicateur `ctx.rag_queried` évitant une seconde requête RAG sans `focus_terms`.
- `mods/axiom.living_memory/` : propagation de `raise_on_error` dans `factextract`, `consolidate`, `reflect` et exclusion des croyances `stale=1` dans `_refresh_models` et `reflect`.
- `mods/axiom.inventory/` : isolation par `save_id` dans `_holder_exists`, `_depth_of`, `_would_cycle`, `_subtree_height`, `remove_item`, `_apply_inventory_row` ; ajout de `holder_kind` dans `diff_inventory` ; validation cycles et `MAX_NEST_DEPTH` dans `validate_inventory_change`.
- `mods/axiom.time/` : gardes `>= 1` dans `CalendarConfig.__post_init__` ; transaction SQL unique sous `mgr.guarded_write(...)` dans `ChroniclerEngine.run()` (avec `import json`).

### Lot 14 — Sécurité Web & Stabilité Qt (C12 + majeurs)
- `main_web.py` : confinement `_is_confined_universe_path(..., allow_bundled=True)` (HTTP 403) sur 15+ endpoints + garde traversal `save_id` ; HTTP 409 doublon `/api/universes/create` ; correction double-imbrication `/api/universes/import` ; édition narration `turn_id == 0` ; garde `is_mod_usable("axiom.time")` sur `/api/session/timeline` ; capture exceptions `resolve_llm_backend` sur `/api/settings` ; désactivation différée de `axiom.ui.web` (`next_launch`) ; capture `BrokenPipeError` SSE + distinction 409 cancel/busy ; `ACTIVE_SESSION_LOCK` (`RLock`) autour de `get_state_snapshot` ; `cancel_event` sous `try:`.
- `web/app.js` : reset `STATE.turnIllustrationUrls`, resync chat sur échec `submitTurn`, `setGenerating(true/false)` sur édition/régénération, et bascule automatique d'onglet actif lorsqu'un mod masque son onglet.
- `mods/axiom.ui.qt/ui/{tabletop_view,constants_sidebar,settings_dialog}.py` & `workers/hardcore_worker.py` : protection `resolve_llm_backend`, garde `(save_id, epoch)` sur `ImageWorker`, annulation des workers sur retour Hub, isolation `report_fault` sur les slots Qt tiers et retrait des onglets désactivés, copie profonde de `mod_settings` + préservation des 4 champs DRY/`trim_stop`, purge complète `get_runtime_tables()` + `delete_save_assets`.

### Lot 15 — Noyau, Importer, Safe-Mode, Mods, Packaging & Tests
- `axiom/kernel/loader.py` & `registry.py` : vérification `version_satisfies` dans `dependents_of()`, promotion `axiom.minimal_chat` avant cascade UI sur hot-disable de `axiom.world`, skip `declare_mod_storage` hors safe-mode en `--safe-mode`, skip des mods déjà actifs dans `bootstrap_all_mods`, reset `_exclusive_rank` sur appel manuel à `set_mod_order()`.
- `axiom/kernel/{importer,llm_creator,tester,store}.py`, `axiom/cli/mods_cmd.py`, `mods/__init__.py` : priorité `_ModRootFinder` devant `_DottedModFinder` ; validation manifeste statique + `expected_mod_id` avant `test_mod()` ; interdiction `mods.axiom.ui.*`/`mods.axiom_ui_*` dans `tester.py` avec exemption stricte `tests/` racine ; rejet membre `"."`, filtrage `axiom_api == KERNEL_API`, et `try/finally` `temp_dir.cleanup()` dans `store.py`.
- `mods/{axiom.turn,axiom.minimal_chat,axiom.rag,axiom.illustrations,core.stat_dynamics,community.survival}/` : validation `json.dumps(schema)` par mod, `_route_output_fields` sans clé `"handler"`, `ctx.on_cleanup` sur `_ENGINES`/`_RAG_SERVICE`/`_SERVICE_HOLDER`, `narrative_text=""` en `minimal_chat`, garde `elapsed_minutes <= 0` dans `core.stat_dynamics`, garde `write_batch is not None` dans `community.survival`.
- `pyproject.toml` & `requirements.txt` : ajout de `"packaging>=23.0"`.
- Tests : ajout de `tests/test_audit_fixes_lot12_to_lot15.py` (14/14), durcissement de `tests/conftest.py` (cas `_REAL_DATA_DIR == _REPO_ROOT` + `BUNDLED_ROOT` + filtre `__pycache__`), mise à jour de `tests/test_web_server.py` (chemins confinés sous `get_universes_dir()`) et `tests/test_savestore.py` (`save-fork` séparé), suppression des fuites permanentes `sys.path.insert(0, ui_root)` dans 3 fichiers de tests.

### Vérification finale
- CI Lot 1 (`tests/` hors `QT_MULTIMEDIA_TESTS`) : **1 381 passed, 0 failed, 0 errors**.
- CI Lot 2 (`QT_MULTIMEDIA_TESTS`) : **56 passed, 0 failed, 0 errors**.
- CI Lot 3 (`mods/*/tests -p tests.conftest`) : **8 passed, 0 failed, 0 errors**.
- `debug/startup_check.py` : **OK**.
