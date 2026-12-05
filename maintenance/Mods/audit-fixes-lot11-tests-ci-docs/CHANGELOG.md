# CHANGELOG — Audit Fixes Lot 11 (Tests, CI & Documentation)

## 2026-12-05

### Tests réparés & tests tautologiques remplacés
- `tests/test_patching_system.py` : alignement de l'assertion sur `"cannot be patched"` (`axiom/cli/mods_cmd.py:320`).
- `tests/test_mod_store_and_packaging.py` : `POST /api/store/install` utilise désormais un dossier confiné sous `get_user_mods_dir()` (200) et vérifie explicitement le rejet 403 hors racine.
- `tests/test_audit_fixes_lot4_to_lot6.py` : passage du vrai `ModManifest` à `_extract_archive(sym_axmod, sym_manifest)` avec capture explicite de `ModLoadError` (`"symlink" in str(exc).lower()`) ; dossier de staging renommé `community.staged_ok`.
- `tests/test_audit_fixes_lot3.py` : remplacement du mock `_FakeHandler` par un vrai `ThreadingHTTPServer` + requête HTTP `POST /api/mods/apply` sur un mod défaillant dans `get_default_staged_mods_dir()` vérifiant un vrai HTTP **422** ; runner `__main__` injecte désormais `tmp_path`.
- `tests/test_memory_mods.py` : remplacement du test vacuous (`memory_mode="lite"`, `llm=None`) par un vrai test en mode `living` avec LLM scripté prouvant l'écriture des faits à époque concordante et l'abandon avant appel LLM sur époque périmée ; renforcement du test de rollback RAG.
- `tests/test_web_and_mods_ui.py` : test `/api/mods/apply` vérifie le refus **403** sur `/tmp` (hors `staged_mods`) et **422** sur mod cassé dans `staged_mods` ; `finally: main_web.ACTIVE_SESSION = None`.
- `tests/test_audit_fixes_lot8_to_lot10.py` : nouvelle suite permanente de non-régression (12/12) couvrant les Lots 8, 9 et 10 (exécutable avec `pytest` ou directement).

### Correctifs bonus découverts par la suite de non-régression
- `main_web.py` : ajout de `_is_confined_universe_path(..., allow_bundled=True)` au début de `_export_universe_file` et `_unpack_save_archive` (fermant le contournement via `POST /api/universes/export` et `POST /api/saves/unpack`).
- `axiom/rules.py` : ajout de `RulesEngine._resolve_key` (insensible à la casse) dans `_evaluate_conditions` et `apply_actions` pour éviter qu'une règle `hp <= 10` ne lise `"0"` au lieu de `"HP": "50"` ou ne duplique la clé.

### CI, isolation & export moteur
- `tests/conftest.py` : isolation de `HOME`, `XDG_CONFIG_HOME`, `XDG_CACHE_HOME` pour les sous-processus (tout en préservant `HF_HOME` pour le cache d'embeddings) + surveillance de `_REAL_CACHE_DIR` dans `_guard_state()`.
- `.github/workflows/tests.yml` & `test.sh` : ajout de `tests/test_vector_threading.py` dans `QT_MULTIMEDIA_TESTS`.
- `export_engine.py` : renforcement de `_FORBIDDEN_IMPORT_RE` (`PySide6`/`PyQt` dynamiques, imports dynamiques multilignes) et ajout d'un avertissement explicite S5 dans `_README_TEMPLATE`.

### Documentation alignée
- `README.md`, `docs/guides/mods{,.en,.fr}.md` : `--repo` (retrait `--repo-url`, `--tag`, `AXIOM_STORE_INDEX_URL`), vrais noms d'ancrage (`axiom.kernel:execute_step` pour `axiom.minimal_chat`, service `sillytavern` pour `axiom.sillytavern`), liste complète des 6 providers Cloud et backend Gemini Image.
- `ARCHITECTURE.md` : table des features encore dans `workers/` (`workers/db_tasks.py`, `workers/import_export_worker.py`) et commande `bash test.sh`.
- `maintenance/PENDING.md` : mise à jour factuelle de `TICKET-090` et `TICKET-126`.
- `maintenance/Mods/ETAT_REEL.md`, `maintenance/Mods/TODO.md`, `maintenance/README.md`, `AXIOM_STATUS.md` : bilan à jour Lots 8–11.
