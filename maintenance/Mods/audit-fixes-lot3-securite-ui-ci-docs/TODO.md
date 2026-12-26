# TODO — Lot 3 : Sécurité, UI runtime, CI & Documentation honnête

## Sécurité & Store / Testeur
- [x] `axiom/kernel/store.py` : extraction ZIP sécurisée contre Zip Slip (`safe_extract_zip`), support des archives avec dossier racine enveloppant, décompression dans un répertoire temporaire avant remplacement atomique de `target_dir`
- [x] `axiom/kernel/store.py` : sélection de la version SemVer la plus haute dans `install_mod_from_store` (`_version_sort_key`, au lieu de `candidates[0]`)
- [x] `axiom/kernel/tester.py` : extraction ZIP sécurisée contre Zip Slip + résolution de racine pour archives enveloppées
- [x] `axiom/kernel/tester.py` : sauvegarde/restauration de `_ACTIVE_REGISTRY` autour de `_test_mod_directory`

## UI Qt, ModsDialog & Web
- [x] `axiom/kernel/loader.py` : ajout de `is_mod_usable(mod_id, config=None, registry=None)` (respecte `--safe-mode`, `STATE_FAILED`/`STATE_FAULTED`/`STATE_REJECTED`/`STATE_SAFE_MODE`/`STATE_MISSING_PY` et les overrides de `config`)
- [x] Bascule des contrôles de visibilité vers `is_mod_usable` dans les 7 vues Qt (`constants_sidebar.py`, `creator_studio_view.py`, `hub_view.py`, `main_window.py`, `settings_dialog.py`, `setup_view.py`, `tabletop_view.py`) et `mods/axiom.help_system/ui/help_system.py` (+ `get_user_mods_dir()` dans `main_window.py:_open_mods_folder`)
- [x] `mods/axiom.ui.qt/ui/mods_dialog.py` : cohérence d'affichage/bouton pour mods promus (`axiom.minimal_chat`) ou en `safe_mode`, utilisation de `set_mod_enabled`, gestion du retour `"next_launch"` de `disable_mod_hot`
- [x] `main_web.py` : `/api/mods/apply` retourne HTTP 422 sur `ModTestsFailedError` au lieu de 500

## CI (TICKET-067)
- [x] Ajout de `tests/test_ui_mods_and_cli.py` à `QT_MULTIMEDIA_TESTS` dans `.github/workflows/tests.yml` et `test.sh`

## Documentation honnête
- [x] `maintenance/Mods/ETAT_REEL.md` & `maintenance/Mods/TODO.md` : retrait des chemins personnels (`/home/frosoore/Projets/...`), mise à jour exacte après Lots 1–3 en laissant visible tout ce qui reste ouvert
- [x] `README.md` : correction des erreurs factuelles (Web UI sans Mod Manager UI, cœur pas encore neutre, `universes/Myria/`, `player_name=`, placement de `--safe-mode`, commandes CLI réelles, 15 mods officiels + 1 exemple, statut PyPI honnête)
- [x] `ARCHITECTURE.md` : mise à jour de la carte des modules avec `mods/`, `axiom/kernel/`, `axiom/storage_registry.py` et `main_web.py`

## Tests & Validation
- [x] Création de `tests/test_audit_fixes_lot3.py` (9/9 PASS) et non-régression `tests/test_audit_fixes_lot1_and_lot2.py` (17/17 PASS) + `py_compile` sur tous les fichiers modifiés
