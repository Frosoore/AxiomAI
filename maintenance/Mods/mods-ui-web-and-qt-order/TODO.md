# TODO — Mods UI (Web Mod Manager + Ordre Qt) & Audit/Complétion Mode Web

## 1. Qt `ModsDialog` — Ordre de priorité & conflits exclusifs (DOC §8)
- [x] Afficher les mods selon `get_user_mod_order(cfg)` + boutons Monter (`▲`), Descendre (`▼`), Réinitialiser (`↺`) persistant `set_user_mod_order`
- [x] Afficher la bannière des conflits de slots exclusifs (`plan.exclusive_conflicts`) avec gagnant et mods éclipsés, bannière `--safe-mode`, plus détail dans la fiche du mod
- [x] Ajouter les clés i18n associées (et les 6 clés manquantes du Web) dans les 10 fichiers `core/locales/*.toml`

## 2. Backend Web (`main_web.py` + `mods/axiom.ui.web` + `axiom/canonize.py`)
- [x] Enrichir `GET /api/mods` (liste rétro-compatible), ajouter `GET /api/mods/overview`, `POST /api/mods/order`, `GET /api/mods/patches`, enrichir `POST /api/mods/toggle` (`dependents`, manifest-aware)
- [x] Ajouter `POST /api/session/illustrate` (parité bouton Illustration Qt) et résoudre `/assets/` dynamiquement (`_data_root() / "assets"`) avec bons types MIME + `unquote`
- [x] Corriger tous les bugs P0/P1 backend : `/api/creator/populate` (`mode`/`custom_text` + support `.db` plat), `/api/creator/save` (`Entities.is_active`), `/api/universes` (`turn_id` + compilation à la volée des univers dossiers), `/api/settings` (filtrage champs `AppConfig`), `/api/session/edit-message` (`hero_intent` + `player_id` + snapshot complet), `/api/session/canonize*` (`origin_turn`/`save_id` + verrou + `cancel_event`), `/api/mods/apply` (confinement staging), fuites FD `mkstemp`, limite JSON POST, assainissement `Content-Disposition`, et robustesse `mods/axiom.ui.web/main.py`

## 3. Frontend Web (`web/`) — Écran Gestionnaire de Mods & complétion SPA
- [x] Ajouter le menu `Mods → Gérer les mods…` et la modale `#modal-mods` (onglet Installés : recherche, filtres, `--safe-mode`, conflits exclusifs, priorité `▲`/`▼`/Reset, toggle, fiche détaillée ; onglet Créateur de mods IA : `/api/mods/generate` + `/api/mods/apply`)
- [x] Ajouter le bouton `Illustrer` en Tabletop + appliquer `applyWebModVisibility()` (`isModUsable`) à tous les contrôles dépendants des mods (SillyTavern, Aide, Illustrations, Temps, Inventaire, Mémoire, RAG, Providers, Stat Dynamics, Canonize)
- [x] Corriger tous les bugs P0/P1 JS/HTML/CSS : `chat-send-btn.onclick` (`[object PointerEvent]`), Creator Meta (`universe_name`/`universe_description`/`companion_mode_enabled`), Creator Calendar (assignation), Creator Rules (format canonique `{operator, clauses}` + `comparator` + `trigger_event.event`), Save Editor onglet TOML (`/api/saves/edit`), Quick Tour `closeAllModals()`, Explain Page `.screen-view.active`, Settings Universe params refresh, Rewind `Object.assign`, garde clavier `Delete` + raccourci `Ctrl+S` Creator, wallpaper `FileReader`, SSE stripping/cleanup, `setGenerating`, calendrier minuit `00:00`, 6 checkboxes `data-tr`, `--subtext` CSS

## 4. Tests & Documentation
- [x] Créer `tests/test_web_and_mods_ui.py` (5/5 PASS) et vérifier non-régression `test_audit_fixes_lot3.py` (9/9 PASS) + `test_audit_fixes_lot1_and_lot2.py` (17/17 PASS)
- [x] Mettre à jour `maintenance/Mods/ETAT_REEL.md`, `TODO.md`, `README.md` et `maintenance/README.md`
