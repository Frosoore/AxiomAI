# DOC — Audit Fixes Lot 2 (Noyau, Patcher, Tour, Providers, RAG, Regenerate)

## Objectif
Corriger les fausses cases cochées du noyau, du patcher, du pipeline de tour, des providers, du RAG et de la régénération identifiées lors de l'audit code-first du 2026-11-21 :
- **Résolveur & Chargeur (K2, K3, K4, K5, K6, K7, K10)** : validation de version des dépendances optionnelles actives, propagation des causes racines sur les identifiants virtuels (`provides`), cascade récursive `STATE_NEXT_LAUNCH`, promotion immédiate de `axiom.minimal_chat` avant les mods UI sans casser l'UI ni s'auto-recharger, séparation de l'ordre utilisateur (emplacements exclusifs) et de l'ordre sous contraintes (hooks/chaînes/collectes), purge `disabled_mods` et `mods.<id>.*`, inclusion de `STATE_NEXT_LAUNCH` dans `get_active_modpack`.
- **Patcher (P1, P4)** : canonisation des cibles `@patchable` (`.` vs `:`) pour éviter les patches morts silencieux, vidage de `_SUSPENDED_MODS` au dégel.
- **Tour, Minimal Chat, Providers, RAG & Regenerate (M3, M5, M6, M8, TICKET-104)** : `auto_commit` dans `axiom.minimal_chat`, `ModContext.is_mod_active`, `after_lore` / `pre_history` dans `axiom.turn`, vrai test de connexion (`is_available()`) et immutabilité de `cfg` dans `axiom.providers`, suppression de la double injection RAG en mode `living`, et refonte de l'injection `prompt_sections` dans `axiom/regenerate.py`.

## Tests
Suite dédiée : `tests/test_audit_fixes_lot1_and_lot2.py` (compatible `pytest` et exécutable directement via `.venv/bin/python tests/test_audit_fixes_lot1_and_lot2.py`).
