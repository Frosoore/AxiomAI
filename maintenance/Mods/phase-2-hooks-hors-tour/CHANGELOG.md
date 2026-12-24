# CHANGELOG — Prévenir les mods hors tour

## 2026-12-24
- `axiom/edits.py` : les deux annonces, faites par la fonction qui écrit, une fois l'écriture validée.
- Bug corrigé : changer de variante (Qt et Web) laissait l'ancien texte dans la mémoire sémantique.
- Les mises à jour de mémoire faites à la main par le Web, Qt (`VectorUpdateWorker`) et `Session.regenerate_variant` disparaissent : seul `axiom.rag` s'en charge.
- Tests : `tests/test_edit_hooks.py`.
