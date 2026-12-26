# CHANGELOG — `[schema]` et mods recommandés

## 2026-12-24
- `[schema]` : `version`, `migrate = "module:fonction"`. Une version déclarée sans mise à niveau réelle est refusée au chargement.
- `[mods]` : voyage dans le `.axiom` et survit à l'aller-retour texte ↔ `.db`. Au début d'une partie, le jeu cite les mods absents, éteints ou trop anciens (Qt, web, ligne de commande).
- Tests : `tests/test_mod_schema_section.py`, `tests/test_recommended_mods.py`.
