# CHANGELOG — Partie de test

## 2026-12-24
- `axiom/testing/mod_game.py` : processus à part, dossiers temporaires, faux conteur. Environ 7 secondes par mod.
- `axiom mod test --no-game` passe cette étape.
- Les 18 mods du dépôt réussissent.
- Test : `tests/test_mod_game.py` (mod correct, plantage, table cachée, retour en arrière faux, dépendance absente).
