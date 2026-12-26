# CHANGELOG — Audit Fixes Lot 6 (Mods officiels, Interfaces Qt & Web)

## 2026-12-05
- **Mods officiels** :
  - `mods/core.stat_dynamics/main.py` & `storage.py` : validation de `entity_id` contre `known_entities` avant `INSERT Active_Modifiers`, conservation des nouveaux modificateurs créés pendant le tour courant (`_new_modifier_ids`), compatibilité tuples bruts + tour 0 dans `fork_modifiers`.
  - `mods/axiom.inventory/inventory.py` & `main.py` : `rollback_inventory` vérifie `had_snapshots` avant suppression et vide `Item_Instances` au tour 0 ; validation détenteur même avec `_pending_container`, déduplication des conteneurs créés dans le même tour, nettoyage des clés internes `_` avant journalisation.
  - `mods/axiom.world/main.py` : gestion `delta=0` + `value` non vide (`stat_set`/Location), clamp `plot_armor` Companion à `0.0`, détection `location` insensible à la casse.
  - `axiom/arbitrator.py` : correction du ternaire inversé sur les résultats RAG non-dict (`r.get("text", "") if isinstance(r, dict) else r`).
  - `mods/axiom.turn/main.py` : garde contre les filtres `final_text_filter` retournant `None`/non-`str`.
  - `mods/axiom.minimal_chat/main.py` : transmission de `player_entity_id`, `sampling_kwargs` et `cfg`.
  - `mods/axiom.providers/main.py`, `axiom/backends/gemini.py`, `axiom/session.py` : transmission de `enable_prompt_cache`, correction du crash `None.strip()` sur `gemini_fallback_model=""`, erreur explicite sur clé Gemini manquante et propagation des `ValueError` de configuration provider.
  - `mods/axiom.help_system/main.py`, `axiom/kernel/context.py`, `mods/axiom.help_system/ui/help_system.py`, `core/locales/*.toml` : import paresseux de `PySide6`, désinstallation propre du tooltip gate via `ctx.on_cleanup()`, câblage du slot `axiom.help_system:contributions`, ajout de `tabletop.image` et des 20 traductions associées (`i18n_check.py` 891/891 ×10, `doc_check.py` 307/307).
  - `axiom/compile.py`, `axiom/decompile.py`, `axiom/dev.py`, `axiom/cli/compile_cmd.py` : résolution automatique de `get_active_registry()` (+ `get_kernel_registry()` en CLI) pour exécuter les hooks `axiom.universe:{compile,decompile,refresh_definition}`.
- **Web (`main_web.py`, `web/app.js`, `web/index.html`, `axiom/paths.py`)** :
  - Correction du 403 systématique sur `POST /api/mods/apply` (autorisation de `get_default_staged_mods_dir()` et `tempfile.gettempdir()`).
  - Correction du 500 `TypeError` sur `POST /api/creator/convert` (appel à `convert_flat_db_to_folder(uni_path)`).
  - Propagation de `TURN_CANCEL` et du LLM d'extraction sur `POST /api/session/canonize`.
  - Confinement de `dest` dans `get_user_mods_dir()` sur `POST /api/store/install` (HTTP 403 en cas d'évasion).
  - Ajout de `paths.get_universes_dir()` dynamique (utilisé partout dans `main_web.py` et `axiom/cli/compile_cmd.py`), initialisation complète de `run_server()` (`register_builtin_providers`, `apply_beta_defaults`, `install_bundled_universes`), support `.png,.json` sur `import-st`, lecture de la config réelle en `--safe-mode`, corrections JS/HTML (`studio-tab-events`, `moveModPriority`, `illustrateCurrentScene`, suppression de "sandboxed").
- **Qt & Workers (`mods/axiom.ui.qt/ui/*`, `workers/import_export_worker.py`, `core/st_parser.py`)** :
  - `creator_studio_view.py` : suivi dynamique des onglets via `self._tab_specs` (F1, tooltips, `retranslate_ui`, `_on_tab_changed`, `update_mod_visibility`).
  - `tabletop_view.py` : `_on_aux_worker_error` dédié (ne corrompt plus `_history`/`_turn_id`), `assets_dir` transmis à `rebuild_from_history`, `extract_facts_now()` déplacé en thread de fond, gating mod corrigé (`_memory_btn`, `_canonize_btn`, `_canon_auto_check`), `in_game_time is not None`, suppression du code mort `ArbitratorEngine`.
  - `settings_dialog.py`, `mods_dialog.py`, `hub_view.py`, `workers/import_export_worker.py`, `core/st_parser.py` : alignement sur `resolve_llm_backend`, `is_mod_enabled_in_config`, `is_mod_usable("axiom.sillytavern")` et fallbacks `tr(..., default=...)`.
- **Vérification** : 100 % des checks live Lot 6 réussis en environnement isolé (`AXIOM_CONFIG_DIR`/`AXIOM_DATA_DIR` temporaires, `QT_QPA_PLATFORM=offscreen`, `HF_HUB_OFFLINE=1`).
