# TODO — Audit Fixes Lot 2 (Noyau, Patcher, Tour, Providers, RAG, Regenerate)

Corrections ciblées issues de l'audit code-first du 2026-11-21 sur la branche `mods`.

- [x] `axiom/kernel/resolver.py` :
  - [x] Vérifier `version_satisfies` sur les dépendances `optional = true` lorsqu'elles sont actives (K4)
  - [x] Propager `why_unavailable` sur les identifiants virtuels (`provides`) via `unavailable_manifests` (K2)
- [x] `axiom/kernel/registry.py` + `axiom/kernel/context.py` + `axiom/kernel/importer.py` :
  - [x] Séparer `_exclusive_rank` (priorité utilisateur) de `_mod_rank` (ordre sous contraintes pour hooks/chaînes/collectes) (K3)
  - [x] Vérifier `_still_in_slot` dans `apply_slot_chain` (isolation en cascade, K6)
  - [x] Exposer `ModContext.is_mod_active(mod_id)` (K11/M5), corriger `KernelRegistry.is_mod_active` hors bootstrap (`load_state=None`), et refuser `spawn_job` après `cleanup()`
  - [x] Ajouter `unregister_mod_root(mod_id)` dans `importer.py`
- [x] `axiom/kernel/loader.py` + `mods_cmd.py` + `store.py` + `llm_creator.py` + `main_web.py` :
  - [x] Cascade récursive de `STATE_NEXT_LAUNCH` dans `ModLoadState.disable` (K7)
  - [x] Promotion immédiate d'`axiom.minimal_chat` pendant la boucle de bootstrap si `turn_pipeline` échoue (avant les mods UI), respect du choix explicite de l'utilisateur, et fin de l'auto-rechargement si on désactive `axiom.minimal_chat` (K2/K7)
  - [x] Cause racine virtuelle (`provides`) dans `bootstrap_all_mods` + `plan_modpack` (`unavailable_manifests`)
  - [x] Corriger `user_order=[]` falsy, purger `mods.<id>.*` / `_ROOTS` sur échec de chargement, ajouter `"time_provider"` à `declare_mod_storage`
  - [x] Inclure `STATE_NEXT_LAUNCH` dans `get_active_modpack` (K10)
  - [x] Helper `set_mod_enabled(cfg, mod_id, enabled)` nettoyant `cfg.disabled_mods` sur réactivation
- [x] `axiom/kernel/patcher.py` :
  - [x] Résoudre l'alias `.` vs `:` vers la clé canonique `@patchable` dans `register_patch` (P1)
  - [x] Vider `_SUSPENDED_MODS` au dégel dans `unlock_patching()` (P4)
- [x] `mods/axiom.minimal_chat/main.py` :
  - [x] Respecter `step_context.auto_commit` (M3), résoudre l'id joueur depuis `intents`, transmettre `min_p`/`dry_multiplier`
- [x] `mods/axiom.turn/main.py` :
  - [x] Isoler les erreurs de `build_dynamic_tool_call_schema`, corriger la déduplication `extra_rules`, brancher `mod_ctx.is_mod_active("axiom.world")` (M5)
  - [x] Corriger `after_lore` (insertion réelle après le bloc Lore) et l'ordre de `pre_history` multiple (M6)
- [x] `mods/axiom.providers/main.py` + `axiom/session.py` :
  - [x] Corriger `ProvidersService.test_connection` (`False` si driver inconnu, appel `is_available()` au lieu de retourner `True`) (M8)
  - [x] Ne plus muter `cfg` en place dans `make_cloud_driver` (`dataclasses.replace`)
  - [x] Respecter `cfg` explicite dans `resolve_llm_backend` via le slot `axiom.turn:llm_backend` (y compris lorsque `axiom.turn` n'a pas déclaré le slot en `EXCLUSIVE`)
- [x] `mods/axiom.rag/main.py` :
  - [x] Éviter la double injection RAG en mode `living` lorsque `axiom.living_memory` est actif
- [x] `axiom/regenerate.py` + `axiom/session.py` :
  - [x] Importer `Any`, passer `registry=self._kernel_registry`, compléter `_DummyCtx` (`db_path`, `history`, etc.)
  - [x] Cibler le vrai message `user` (pas `CRITICAL REMINDER`), isoler chaque section de prompt individuellement, insérer avant le remplacement de schéma (TICKET-104)
- [x] Créer la suite de tests `tests/test_audit_fixes_lot1_and_lot2.py` (17/17 passés) + mettre à jour `tests/test_mods_decoupling_and_effectivity.py` (M5)
