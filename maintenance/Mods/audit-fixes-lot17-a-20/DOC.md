# Lots 17 à 20 — Corrections de l'audit code-first du 2026-12-22

## Objectif
Corriger l'ensemble des crashs critiques, fuites de ressources (`Errno 24` ChromaDB), fausses assertions ✅, failles de persistance/confinement Web et bugs noyau/mods/UI relevés lors de la vérification code-first intégrale de la branche `mods` (`HEAD = 5d7345c`).

## Découpage
- **Lot 17** : crashs critiques en production (`llm_creator`, Hardcore Qt, Claude Settings Qt) + fuite FD ChromaDB (`RagService`/`VectorMemory`).
- **Lot 18** : corrections des fausses assertions ✅ et intégrité des données (`UniversalClient` temp 0.7, mémoire vivante rewind/`stale`/`DELETE`/`_pending`, `pack_universe` entités runtime, inventaire cycles/conteneurs/fork FK, WAL backup, `Session.fork`/`load`, `State_Cache`, `regenerate`, `compile`/`dev`).
- **Lot 19** : noyau, patcher, résolveur, chargeur, store, CLI et mods métier (`PUBLIC_SLOTS`, patcher unfrozen/lock/AROUND, `STATE_NEXT_LAUNCH`, conflits résolveur, `custom_rules`, `timekeeper`, `illustrations`, `axiom.turn`).
- **Lot 20** : confinement et verrous Web, UI Qt/Web, harnais golden, tests de non-régression (`tests/test_audit_fixes_lot17_to_lot20.py`), validation des 3 lots CI et mise à jour documentaire.
