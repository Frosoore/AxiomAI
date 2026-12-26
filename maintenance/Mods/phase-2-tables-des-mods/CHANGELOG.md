# CHANGELOG — Chaque mod crée ses tables

## 2026-12-24
- Le noyau crée ou met à jour les tables de tous les mods installés, activés ou non (`create_mod_tables`). La panne d'un mod est journalisée et annulée seule.
- Bug corrigé : l'ancien sac (`Items_Inventory`) était repris à chaque ouverture tant que l'inventaire était vide. Un joueur qui avait tout jeté retrouvait ses objets. La reprise n'a plus lieu qu'à la création de `Item_Instances`, et l'affichage ne lit plus l'ancien sac.
- `axiom.schema.ensure_*` et `migrate_{inventory_tables,active_modifiers_table,timeline_table}` n'existent plus : voir le `tables.py` de chaque mod.
- Tests : `tests/test_mod_tables.py`.
