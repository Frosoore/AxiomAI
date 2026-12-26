# CHANGELOG — Partie de test

## 2026-12-24
- `axiom/testing/mod_game.py` : processus à part, dossiers temporaires, faux conteur. Environ 2 secondes par mod, sans la mémoire sémantique (sauf pour un mod qui en dépend).
- `axiom mod test --no-game` passe cette étape.
- Les 18 mods du dépôt réussissent.
- Test : `tests/test_mod_game.py` (mod correct, plantage, table cachée, retour en arrière faux, dépendance absente).
