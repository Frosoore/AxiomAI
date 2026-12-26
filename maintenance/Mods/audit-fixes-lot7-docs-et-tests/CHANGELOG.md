# CHANGELOG — Audit Fixes Lot 7 (Documentation véridique & Renforcement des tests)

## 2026-12-05
- **Harnais, corrections bonus & Tests** :
  - `axiom/testing/golden_harness.py` : comparaison insensible à la casse des noms de tables SQLite.
  - `axiom/events.py` : correction de `EventSourcer.state_at()` qui n'amorçait pas depuis `Entity_Stats` ni les alias canoniques (découvert directement en peuplant `Snapshots` dans `test_golden_step.py`).
  - `axiom/kernel/llm_creator.py` : `get_default_staged_mods_dir()` respecte désormais `AXIOM_DATA_DIR` / `paths.configure()` et `get_app_cache_dir()` (hermétisme total des tests et multiplateforme).
  - `tests/conftest.py` : réinitialisation de `set_safe_mode(False)` avant et après chaque test.
  - `tests/test_golden_step.py` : ajout de `Snapshots` et `Fired_Scheduled_Events`, mutations post-S8 (T9–T10) dans `Facts`, `Observations`, `Mental_Models`, `Mod_KV`, `Snapshots` et `Fired_Scheduled_Events`, et ajout d'un contrôle positif sur `test_session_epoch_bump_and_stale_worker_discard`.
  - `tests/test_audit_fixes_lot3.py` : remplacement du grep statique sur `/api/mods/apply` par un vrai appel `AxiomWebHandler` vérifiant le statut HTTP 422.
  - `tests/test_audit_fixes_lot4_to_lot6.py` : nouvelle suite dédiée de 18 tests de non-régression couvrant les Lots 4, 5 et 6 (compatible `pytest` et exécutable directement).
- **Documentation véridique** :
  - `docs/guides/mods.md`, `docs/guides/mods.en.md`, `docs/guides/mods.fr.md` : réalignement complet sur les 15 mods officiels + `community.survival`, suppression des mentions de sandbox inexistant, exemple `main.py` fonctionnel, ordre `--safe-mode`, statut réel Store & PyPI.
  - `README.md` : correction du lien FR inversé (`docs/guides/mods.fr.md`), remplacement de `community.lockpicking` par `community.survival`, `bash test.sh`, exemple `main.py` corrigé.
  - `ARCHITECTURE.md` : alignement `mods/axiom.ui.qt/ui/`, `resolve_llm_backend`, Web SPA déjà actif, note PyPI S5.
  - `AXIOM_STATUS.md`, `maintenance/Mods/ETAT_REEL.md`, `maintenance/Mods/TODO.md`, `maintenance/README.md` : suppression des symboles inexistants (`all_runtime_table_names`, `_TLS.freeze_depth`, `_fault_mod`, `DEFAULT_STORE_INDEX_URL`), résolution des contradictions internes et indexation complète des Lots 4 à 7.
- **Vérification finale** : 60/60 fichiers Python compilés (`py_compile`), `i18n_check.py` (891/891 ×10), `doc_check.py` (307/307), 18/18 `test_audit_fixes_lot4_to_lot6.py`, `test_golden_step.py` renforcé et `test_audit_fixes_lot3.py` tous au vert.
