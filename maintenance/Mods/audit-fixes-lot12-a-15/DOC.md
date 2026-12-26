# DOC — Audit code-first & correctifs Lots 12 à 15

## Objectif
Vérifier directement dans le code source l'ensemble des affirmations portées par `maintenance/Mods/ETAT_REEL.md`, `TODO.md`, `DOC.md`, `review-2026-10-03/` et `corrections-2026-10/`, puis corriger intégralement les 4 lots de priorité identifiés (crashs directs sur HEAD, intégrité données/oracle/providers, sécurité Web & stabilité Qt, finition noyau/mods/packaging) avec validation complète sur les 3 lots CI.

## Décisions techniques notables
- **Confinement Web (`main_web.py`)** : toute route manipulant un `db_path` ou chemin d'univers passe par `_is_confined_universe_path(..., allow_bundled=True)` et renvoie HTTP `403` hors périmètre (univers utilisateur, saves séparées, ou univers embarqués en lecture).
- **Étanchéité noyau ↔ mods (`axiom/dev.py`)** : la protection des `Item_Definitions` référencées au runtime passe par l'introspection dynamique des tables renvoyées par `axiom.storage_registry.get_runtime_tables()`, sans SQL codé en dur vers `Item_Instances`.
- **Registre & ordre exclusif (`axiom/kernel/registry.py`, `loader.py`)** : `set_mod_order()` réinitialise `_exclusive_rank` pour qu'un appel programmatique direct s'applique aussi aux slots `EXCLUSIVE`, tandis que le chargeur applique immédiatement `set_exclusive_order(effective_order)` et `set_patch_mod_order(effective_order)` derrière.
- **Oracle Golden (`axiom/testing/golden_harness.py`)** : quand `at_turn is None`, le canonicalizer inspecte la base entière sans tronquer à `target_turn`, empêchant de masquer des lignes futures orphelines après un rewind ou un fork.
- **Isolation hermétique quand le dépôt est cloné dans `~/AxiomAI` (`tests/conftest.py`)** : `_remap` redirige `DATA_DIR` et les sous-dossiers de données (`universes`, `saves`, `vector`, `assets`, `backups`, `logs`) sans remapper les dossiers sources du dépôt ni `BUNDLED_ROOT`.
- **Non-régression dédiée** : `tests/test_audit_fixes_lot12_to_lot15.py` couvre les 14 principaux invariants des Lots 12–15.

## Limites toujours ouvertes (assumées)
- **K12 / C4 (`TICKET-111`)** : extraction complète des champs RPG/LLM de `KernelStepContext` et sortie de `llm_creator.py` hors de `axiom/kernel/`.
- **S5 (`axiomai-engine` PyPI sans `mods/`)** : toujours non prêt pour publication autonome sans repli minimal intégré ou mods essentiels embarqués (note explicite ajoutée au `README.md`).
- **0e (`TICKET-113`), C3, S2/S3, D-6** : inchangés (différés / décision humaine).
