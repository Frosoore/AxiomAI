# CHANGELOG — Mods UI (Web Mod Manager + Ordre Qt) & Audit/Complétion Mode Web

## 2026-11-22 — Implémentation complète et vérifiée

### 1. Qt `ModsDialog` (`mods/axiom.ui.qt/ui/mods_dialog.py`)
- Tri de la liste selon l'ordre de priorité utilisateur (`get_user_mod_order`) + boutons `▲` / `▼` / `↺` (`set_user_mod_order` + `save_config`).
- Affichage d'une bannière `--safe-mode` et d'une bannière de conflits de slots exclusifs (`plan.exclusive_conflicts`), ainsi que le rôle du mod (🏆 gagnant / ⚠️ éclipsé) dans sa fiche détaillée.
- Ajout des 18 nouvelles clés i18n (ordre/conflits + 6 clés Web manquantes) dans les 10 fichiers `core/locales/*.toml`.

### 2. Audit, correctifs et complétion Backend Web (`main_web.py`, `mods/axiom.ui.web/main.py`, `axiom/canonize.py`)
- **API Mods complète** : enrichissement rétro-compatible de `GET /api/mods`, ajout de `GET /api/mods/overview`, `POST /api/mods/order`, `GET /api/mods/patches`, enrichissement de `POST /api/mods/toggle` (`dependents`, manifest-aware), confinement de `staged_dir` sur `POST /api/mods/apply`.
- **Illustrations à la demande & assets dynamiques** : ajout de `POST /api/session/illustrate`, résolution dynamique de `/assets/` sur `paths._data_root() / "assets"` avec types MIME réels et `unquote`.
- **Correctifs critiques** :
  - `POST /api/creator/populate` & `/api/creator/populate/apply` : passage des bons arguments (`mode`, `custom_text`) et support des univers `.db` plats (plus de `TypeError` ni `NotADirectoryError`).
  - `GET /api/universes` + `_ensure_universe_db()` : calcul réel de `turn_id` pour chaque sauvegarde (corrige Hub/Setup/Fork) et compilation à la volée des univers dossiers frais.
  - `POST /api/creator/save` : préservation de `Entities.is_active`.
  - `POST /api/settings` : filtrage des clés sur `dataclasses.fields(AppConfig)` (ne crashe plus sur une clé inconnue).
  - `POST /api/session/edit-message` : prise en charge de `hero_intent`, transmission de `player_id` et snapshot complet (`hardcore_death`, `lore_hits`, etc.).
  - `POST /api/session/canonize*` & `axiom/canonize.py` : transmission de `origin_turn`/`save_id`, `LAST_CANONIZE_LOCK`, remise à `None` de `cancel_event` en `finally`.
  - Hygiène/sécurité : `os.close(fd)` sur `mkstemp`, limite de taille POST JSON, sanitisation `Content-Disposition`, `is_mod_usable` sur `import-st`.
  - `mods/axiom.ui.web/main.py` : isolation par mod d'un champ `order` invalide et tolérance des champs numériques vides dans `save_settings`.

### 3. Frontend Web (`web/index.html`, `web/app.js`, `web/style.css`)
- **Écran Gestionnaire de Mods (`#modal-mods`)** + menu `Mods → Gérer les mods…` : onglet Installés (recherche, filtres, bannières safe-mode/conflits, priorité `▲`/`▼`/Reset, activation/désactivation, fiche détaillée) + onglet Créateur de mods IA (`/api/mods/generate` + `/api/mods/apply`).
- **Bouton Illustrer (`#btn-illustrate-scene`)** en Tabletop + visibilité runtime complète `applyWebModVisibility()` (`isModUsable`) pour tous les mods.
- **Corrections P0/P1 JS/HTML/CSS** : clic sur « Envoyer » (n'envoie plus `"[object PointerEvent]"`), Creator Meta (`universe_name`/`universe_description`/`companion_mode_enabled`), Creator Calendar (persistance sur nouveaux univers), Creator Rules (format `{operator, clauses}` + `comparator` + `trigger_event.event`), Save Editor onglet TOML (`/api/saves/edit`), Quick Tour (`closeAllModals()`), Explain Page (`.screen-view.active`), Settings Universe params refresh, Rewind (`Object.assign`), garde `Delete` Map + `Ctrl+S` Creator, wallpaper `FileReader`, SSE stripping/cleanup, `setGenerating`, calendrier minuit `00:00`, 6 checkboxes `data-tr`, variable CSS `--subtext`.

### 4. Vérification
- `py_compile` : OK sur tous les fichiers modifiés.
- `tests/test_web_and_mods_ui.py` : **5/5 PASS**.
- `tests/test_audit_fixes_lot3.py` : **9/9 PASS**.
- `tests/test_audit_fixes_lot1_and_lot2.py` : **17/17 PASS**.
