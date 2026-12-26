# CHANGELOG — Le héros compagnon devient un mod

## 2026-12-24
- `Session._get_hero_decision`, `_find_hero_entity`, `_get_hero_id_from_metadata` et `build_hero_decision_prompt` déplacés dans `mods/axiom.companion/`.
- Même comportement : une IA du héros injoignable arrête le tour avant toute écriture, sans désactiver le mod.
- Lecture de `State_Cache` partagée : `EventSourcer.read_all_stats`.
- Tests : `tests/test_companion_mod.py` ; ceux de `test_session.py` visent le mod.
