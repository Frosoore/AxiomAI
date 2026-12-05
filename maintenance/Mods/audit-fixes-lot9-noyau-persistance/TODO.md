# TODO — Audit Fixes Lot 9 (Noyau, Patcher, Créateur, Store, CLI & Persistance)

## Noyau, Patcher, Créateur, Store & CLI
- [x] `axiom/kernel/loader.py` : recalcul de `set_mod_order` / `set_exclusive_order` / `set_patch_mod_order` après la boucle de bootstrap ; vérification `version_spec` dans `_dependency_loaded` ; promotion `axiom.minimal_chat` dans `_on_fault` avant cascade ; `_can_cascade_hot` cohérent ; normalisation `MOD.TOML` -> `mod.toml` dans `_extract_archive`.
- [x] `axiom/kernel/patcher.py` : vérification `record in _SUSPENDED_RECORDS` dans `dispatch_patch` et `_make_around_chain` ; verrou `_freeze_lock` autour des mutations de registres de patches.
- [x] `axiom/kernel/resolver.py` : filtrage par `version_spec` des fournisseurs virtuels `provides` dans `_toposort` ; déduplication `mod_id` et respect de la propriété des règles de slots dans `compute_exclusive_conflicts`.
- [x] `axiom/kernel/manifest.py` & `dependencies.py` : rejet `bool`/`float` pour `axiom_api`, validation stricte des champs listes et règles `[provides_slots]`, validation `_SQL_IDENT_RE` sur `custom.table`, casse `locales/` en archive ; évaluation marqueurs PEP 508 et repli stdlib via `api.version_satisfies`.
- [x] `axiom/kernel/registry.py`, `context.py`, `kv_store.py`, `mods/__init__.py` : `_still_registered` dans `invoke_hook_unguarded`, paramètre `activate=True` sur `KernelRegistry`, pile de services réversible, garde `cleaned_up` dans `ModContext`, suppression du `CREATE TABLE` sur lectures `kv_store` + `BEGIN IMMEDIATE` sur `_write_now`, alias `_` dans `mods/__init__.py`.
- [x] `axiom/kernel/llm_creator.py`, `tester.py`, `scaffold.py`, `dev.py`, `store.py`, `main_web.py`, `axiom/cli/mods_cmd.py`, `play.py` : vérif `manifest.id` dans `apply_generated_mod` + retrait `/tmp` de `/api/mods/apply` ; fixes `tester.py`, `scaffold.py`, `dev.py`, `store.py`, `mods_cmd.py`, `play.py`.

## Phase 0 & Persistance
- [x] `axiom/saves.py` & `axiom/events.py` : `apply_correction` avec `force_full=True` ; `rebuild_state_cache` avec `aliases` ; `validate_integrity` filtré sur `Entities.is_active = 1`.
- [x] `axiom/dev.py` & `axiom/decompile.py` & `axiom/compile.py` : préservation des `Item_Definitions` référencés par `Item_Instances`, `ensure_entity_type` avant `Stat_Type_Links`, `IntegrityError` -> `CompileError` ; export `is_container`/`capacity` et filtre `origin = 'definition'` dans `decompile_universe` (+ `closing()`) ; clés de payload harmonisées sur les hooks `axiom.universe:*`.
- [x] `axiom/session.py`, `checkpoint.py`, `savestore.py`, `config.py`, `storage_registry.py`, `schema.py`, `regenerate.py`, `arbitrator.py` : tous les correctifs appliqués et vérifiés en live (12/12).
