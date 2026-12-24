# CHANGELOG — Sauvegarde de secours en CLI, docs API, patches après rechargement

## 2026-12-24
- `database/backup_manager.py` devient `axiom/backup.py`. C'est la valeur par défaut de `set_rewind_backup_handler`.
- `docs/api/{runtime,memory,content}.md` et les guides ne citent plus de module absent d'`axiom/`.
- `axiom.kernel.patcher.reinstall_patches`, appelé par `reload_mod_instance`. Si la fonction visée a disparu, le mod du patch est signalé en panne.
- Tests : `tests/test_patches_after_reload.py`, `tests/test_backup_manager.py`.
