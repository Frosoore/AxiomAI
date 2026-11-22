# DOC — Lot 3 : Sécurité, UI runtime, CI & Documentation honnête

## Objectif
Clôturer le troisième et dernier lot de corrections issu de l'audit code-first de la branche `mods` :
1. **Sécurité des archives `.axmod`** : bloquer le Zip Slip dans le store et le testeur, éviter la suppression destructive avant validation de l'archive, choisir la plus haute version SemVer dans le store, et préserver `_ACTIVE_REGISTRY` pendant `test_mod()`.
2. **Visibilité UI fidèle au runtime** : introduire `is_mod_usable()` dans `axiom/kernel/loader.py` pour que les vues Qt et `axiom.help_system` tiennent compte de l'état réel du processus (`--safe-mode`, mods en échec/fautifs/rejetés) tout en restant compatibles avec les changements de config en mémoire (tests `SettingsDialog`). Corriger les incohérences visuelles et de désactivation dans `ModsDialog`, ainsi que le code HTTP 422 de `/api/mods/apply`.
3. **CI** : isoler `tests/test_ui_mods_and_cli.py` dans `QT_MULTIMEDIA_TESTS` (TICKET-067).
4. **Documentation honnête** : aligner `ETAT_REEL.md`, `TODO.md`, `README.md` et `ARCHITECTURE.md` sur l'état réel du code, sans masquer les chantiers encore ouverts.
