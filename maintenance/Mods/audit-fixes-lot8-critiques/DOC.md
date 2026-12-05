# DOC — Audit Fixes Lot 8 (Bugs CRITIQUES C1–C7)

## Objectif
Éliminer les 7 défauts critiques confirmés lors de l'audit code-first du 2026-12-05 :
1. `TurnWriteBatch.commit_all` exécutant ses `post_commit_callbacks` avant le commit effectif de `_ClosingConnection` (C1).
2. Double application / incrustation permanente des modificateurs temporaires et crash FK dans `core.stat_dynamics` (C2, C3).
3. Absence de confinement de chemin sur plusieurs routes Web Creator/Universes/Saves (C4) et Path Traversal `save_id` dans `savestore.unpack_save` (C5).
4. Destruction silencieuse de `Stat_Type_Links` et `Lore_Book.keywords` par `SaveFullUniverseTask` (C6).
5. Exemple canonique de mod cassé au runtime (`description` vs `instruction`) et dans `test_canonical_mod_example.py` (C7).
