# CHANGELOG — Lot 16

## 2026-12-18
- **Suivi** : `ETAT_REEL.md`, `TODO.md`, `PENDING.md`, `maintenance/README.md` alignés sur l'audit
  code-first (K2 ⚠ D2 ; K7 sans activation à chaud ; K9 sans politique `events` ; M1 tables de mods
  encore dans le noyau ; 0a tables insérées à la main ; TICKET-104 partiel ; refs de lignes corrigées).
- `axiom/regenerate.py` : paramètre `mode=` (sinon lu dans `Saves.difficulty`, helper `_read_save_mode`),
  transmis à `build_narrative_prompt` et au contexte des sections ; `axiom/session.py` passe `self._mode`.
- `mods/axiom.inventory/main.py` : `handle_inventory_changes` n'écrit plus l'événement `inventory_<action>`
  à la validation mais dans l'opération du commit, après une application réussie ; un échec
  (`InventoryError`) retire le changement du résultat et ajoute un `correction_hint` au tour.
- `mods/axiom.living_memory/observations.py` : `apply_consolidation` garde `prev_statement` dans
  `history` à chaque UPDATE ; `rollback_observations` (rewind + fork) restaure le texte à N.
- `main_web.py` : `AxiomWebHandler._reject_if_turn_busy()` → 409 sur `/api/mods/toggle` et
  `/api/session/memory/{fact,belief,model}` pendant un tour.
- `axiom/session.py` : `resolve_tick` ne remplace plus une température 0,7 explicite ;
  `axiom/cli/play.py` : `--temperature`/`--top-p` et `play_loop` à `None` par défaut (= réglages).
- Docstrings corrigées : `rollback_inventory` (vidage « C2 » documenté), `rollback_mental_models`.
- Essayé puis annulé : ne plus désactiver un mod dont une section lève en regenerate. Contraire au
  DOC §6.1 et au test `test_lot2_regenerate_user_target_isolation_and_context`.
- Tests : `tests/test_audit_fixes_lot16.py` (6 tests, tous rouges sur l'ancien code).
