# DOC — Audit Fixes Lot 4 (Noyau, Patcher, Testeur, Outils, Store)

Objectif : corriger les bugs critiques et hauts détectés dans la couche noyau (`axiom/kernel/` et `axiom/cli/mods_cmd.py`) lors de l'audit code-first de `9ddadb8` :
- robustesse de la résolution (`InvalidRequirement`, cascade `disable_mod_hot` / `turn_pipeline` / `raw_code`),
- cohérence de `is_mod_usable` et des archives `.axmod`,
- sécurité de `patcher.py` (double alias non-`@patchable`, fuite hors gel),
- fiabilité des outils (`test_mod`, `validate`, `scaffold`, `dev`, `update`) et vrai remplacement atomique dans `store.py` / `llm_creator.py`.
