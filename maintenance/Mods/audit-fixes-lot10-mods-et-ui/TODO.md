# TODO — Audit Fixes Lot 10 (Mods officiels & Interfaces Qt / Web)

## Mods officiels & Backends
- [x] Singletons scindés + `ctx.on_cleanup` : `axiom.providers`, `axiom.sillytavern`, `axiom.help_system`, `axiom.ui.qt`, `axiom.living_memory` ; priorité du slot `axiom.providers:drivers` sur les drivers natifs.
- [x] `axiom/backends/gemini.py` : `_make_generate_config` dans `stream_tokens()` (`enable_prompt_cache`) ; flush des `pending_system_injections` en fin de `_translate_messages()`.
- [x] `mods/axiom.illustrations/` : préservation du prompt négatif ComfyUI ; `_epoch_valid()` fail-closed + garde `guarded_write` sur l'image.
- [x] `mods/axiom.inventory/` : validation `dest_holder` et quantité sur `move`, déduplication de conteneur créé au même tour, garde conteneur non vide sur `remove`, alignement fork/rewind tour 0 dans `storage.py`.
- [x] `mods/axiom.time/` : intervalle fallback 720 min + garde d'époque Chronicler ; `CalendarConfig` dans `on_gather_context` + garde division par zéro dans `time_system.py`.
- [x] `mods/axiom.sillytavern/main.py` : import paresseux de `PIL.Image`.
- [x] `mods/axiom.world/main.py` : `plot_armor` `stat_set` uniquement si `curr >= 0`, résolution insensible à la casse dans la cascade de règles et pour `"Location"`.
- [x] `mods/axiom.living_memory/` : `run_extract_now` vérifie mode/LLM avant de vider `_pending` + verrou `_busy` ; arrêt immédiat de `distil_turns_to_memory` si époque périmée ; `_refresh_models` respecte `raise_on_error` ; `rollback_observations` tronque `history`.
- [x] `mods/axiom.rag/main.py`, `mods/axiom.help_system/ui/help_system.py`, `mods/axiom.ui.web/main.py` : `mod_ctx.get_service`, import `Any`, parsing numérique sûr.

## Interfaces Qt & Web
- [x] Réactivation d'un mod `STATE_NEXT_LAUNCH` (`loader.py` `cancel_disable_next_launch`, `mods_dialog.py`, `main_web.py`).
- [x] Qt `SettingsDialog` : préservation de `llm_backend` cloud hors onglet Cloud ; fix race `_save_personas_async` + chemin dynamique `_resolve_global_db_file()` ; fix `_show_help` par référence de widget.
- [x] Qt `CreatorStudioView` : fix `_on_map_populate_requested` (référence `self._map_populate_worker` + chaînage après save).
- [x] Qt `TabletopView` : fix race `_on_rewind_clicked`, `load_full_game_state` dans `_finalize_rewind`, gardes `turn_id <= 0` / `_rewind_in_progress` / nettoyage `_edit_rollback_pending_input` sur erreur.
- [x] `main.py` & `main_window.py` : retrait import inutilisé `PySide6.QtMultimedia`, import paresseux de `MainWindow`, code de sortie non-zéro sur échec `run_checks()`, `get_app_cache_dir()` pour crash log.
- [x] Web `main_web.py` & `web/app.js` : gardes `TURN_BUSY`/`TURN_CANCEL`/`turn_id <= 0` sur `/api/session/regenerate` et `/api/session/edit-message`, rejet 404 de `mod_id` inconnu sur `/api/mods/toggle`, MAJ `ACTIVE_SESSION._time_llm` dans `/api/settings`, bouton Mémoire web conditionné à `livingUsable`, message génération mod véridique.
- [x] Bonus : fix `axiom_paths._data_root_override` dans `axiom/kernel/store.py`.
- [x] **Vérification** : 8/8 scénarios live Lot 10 verts.
