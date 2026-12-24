# TODO — Chaque mod crée ses tables (TICKET-136)

- [x] Clé `create = "module:fonction"` dans `[storage]`, lancée par le noyau (création, ouverture, rewind, fork)
- [x] `tables.py` dans `axiom.living_memory`, `axiom.time`, `axiom.inventory`, `core.stat_dynamics`
- [x] `axiom/schema.py` et `storage_registry.py` ne nomment plus ces tables
- [ ] Tables de définition d'univers (objets, lieux, événements programmés) : restent au noyau, elles font partie du format d'univers
