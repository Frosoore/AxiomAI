# CHANGELOG — Lot 3 : Sécurité, UI runtime, CI & Documentation honnête

## 2026-11-22 — Lot 3 terminé et vérifié

### Sécurité & Store / Testeur
- `axiom/kernel/store.py` : ajout de `safe_extract_zip()` bloquant Zip Slip (chemins absolus, lettres de lecteur Windows, `..`, symlinks, échappement hors destination) et gérant les archives enveloppées dans un dossier unique ; extraction dans un dossier de staging avant remplacement de `target_dir` ; sélection de la plus haute version SemVer via `_version_sort_key()`.
- `axiom/kernel/tester.py` : utilisation de `safe_extract_zip()` dans `test_mod()` ; sauvegarde et restauration de `_ACTIVE_REGISTRY` autour de `_test_mod_directory()`.

### UI Qt, `ModsDialog` & Web
- `axiom/kernel/loader.py` : ajout de `is_mod_usable(mod_id, config=None, registry=None)` combinant l'état réel du processus (`--safe-mode`, `STATE_FAILED`, `STATE_FAULTED`, `STATE_REJECTED`, `STATE_SAFE_MODE`, `STATE_MISSING_PY`) et les préférences `config`.
- `mods/axiom.help_system/ui/help_system.py` + 7 vues Qt (`constants_sidebar.py`, `creator_studio_view.py`, `hub_view.py`, `main_window.py`, `settings_dialog.py`, `setup_view.py`, `tabletop_view.py`) : bascule vers `is_mod_usable()` ; `main_window.py:_open_mods_folder` pointe vers `get_user_mods_dir()`.
- `mods/axiom.ui.qt/ui/mods_dialog.py` : alignement icône/compteurs/bouton pour les mods promus (`axiom.minimal_chat`) et `next_launch_off` ; utilisation de `set_mod_enabled()` ; message dédié quand `disable_mod_hot()` retourne `"next_launch"`.
- `main_web.py` : `/api/mods/apply` capture `ModTestsFailedError` et répond HTTP `422` au lieu de `500`.

### CI & Documentation
- `.github/workflows/tests.yml` & `test.sh` : ajout de `tests/test_ui_mods_and_cli.py` dans `QT_MULTIMEDIA_TESTS` (TICKET-067).
- `maintenance/Mods/ETAT_REEL.md` & `maintenance/Mods/TODO.md` : suppression des chemins personnels, bilan honnête post-Lots 1–3.
- `README.md` & `ARCHITECTURE.md` : alignement sur le code réel (`universes/Myria/`, `player_name=`, `axiom --safe-mode play`, commandes CLI réelles, 15 mods officiels + 1 exemple, statut Web/PyPI, carte `mods/` + `axiom/kernel/`).

### Vérification
- `py_compile` : OK sur tous les fichiers modifiés.
- `tests/test_audit_fixes_lot3.py` : **9/9 PASS**.
- `tests/test_audit_fixes_lot1_and_lot2.py` : **17/17 PASS** (non-régression).
