# CHANGELOG — Audit Fixes Lot 10 (Mods officiels & Interfaces Qt / Web)

## 2026-12-05
- **Mods officiels & Gemini** :
  - Singletons unifiés via `get_active_registry().get_service(...)` + `ctx.on_cleanup` dans `axiom.providers`, `axiom.sillytavern`, `axiom.help_system`, `axiom.ui.qt` et `axiom.living_memory`. Priorité des contributions tierces du slot `axiom.providers:drivers` sur les drivers natifs.
  - `axiom/backends/gemini.py` : `stream_tokens()` passe désormais par `_make_generate_config()` (`enable_prompt_cache`), et `_translate_messages()` flushe les `pending_system_injections` en fin de conversation.
  - `mods/axiom.illustrations/` : fallback ComfyUI conditionné à `not prompt_replaced` (ne détruit plus le prompt négatif), `_epoch_valid()` fail-closed + `guarded_write` sur le cleanup d'image périmée.
  - `mods/axiom.inventory/` : validation `dest_holder` et quantité sur `move`, enregistrement des conteneurs ajoutés au même tour dans `created_containers`, garde conteneur non vide sur `remove`, alignement fork/rewind tour 0 dans `storage.py`.
  - `mods/axiom.time/` : `CalendarConfig` dans `on_gather_context`, garde `minutes_per_year <= 0` dans `time_system.py`, intervalle fallback 720 min (`_DEFAULT_TRIGGER_INTERVAL`) + garde d'époque dans `ChroniclerEngine.run()`.
  - `mods/axiom.sillytavern/main.py` : import paresseux de `PIL.Image` (fonctionne sans Pillow pour `.json`).
  - `mods/axiom.world/main.py` : `plot_armor` sur `stat_set` uniquement si `curr_val >= 0`, `_resolve_stat_key` dans la cascade de règles, `"Location"` insensible à la casse.
  - `mods/axiom.living_memory/` : verrou `_busy` et validation mode/LLM avant vidage de `_pending` dans `run_extract_now`, court-circuit immédiat sur époque périmée dans `distil_turns_to_memory`, propagation d'erreur dans `_refresh_models` si `raise_on_error=True`, purge des entrées futures de `history` dans `rollback_observations`.
  - `mods/axiom.rag/main.py`, `mods/axiom.help_system/ui/help_system.py`, `mods/axiom.ui.web/main.py` : `mod_ctx.get_service`, `from typing import Any`, parsing numérique sûr.
- **Interfaces Qt & Web** :
  - `axiom/kernel/loader.py` : `ModLoadState.cancel_next_launch()` + `cancel_disable_next_launch()`, branchés dans Qt `ModsDialog` et Web `/api/mods/toggle`.
  - Qt `SettingsDialog` (`_selected_provider_mode`, signal avant start dans `_save_personas_async`, `_resolve_global_db_file()`, `_show_help` par widget), `CreatorStudioView` (`_pending_map_populate_text` + `self._map_populate_worker`), `TabletopView` (`_on_rewind_clicked` signal avant start, `load_full_game_state`, gardes `turn_id <= 0`/`_rewind_in_progress` + reset dans `_on_aux_worker_error`), `main_window.py` (retrait import inutilisé `PySide6.QtMultimedia`), `main.py` (import paresseux `MainWindow`, exit code 1 sur échec `run_checks()`, `get_app_cache_dir()`).
  - Web `main_web.py` (`TURN_BUSY`/`TURN_CANCEL`/`turn_id <= 0` sur `/api/session/regenerate` et `/api/session/edit-message`, 404 sur `mod_id` inconnu dans `/api/mods/toggle`, MAJ `_time_llm` dans `/api/settings`) et `web/app.js` (`#btn-open-memory` sur `livingUsable`, message génération mod véridique).
  - Fix `axiom_paths._data_root_override` dans `axiom/kernel/store.py`.
- **Vérification** : 8/8 scénarios live Lot 10 verts.
