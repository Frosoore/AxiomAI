# CHANGELOG — Événements et réducteurs des mods

## 2026-12-24
- `axiom/kernel/journal.py`. Un événement s'écrit `mod.<id>.<type>` dans `Event_Log`, avec le tour.
- Bug corrigé : pendant la réécriture d'un ancien tour, `ctx.store.get` lisait la valeur actuelle au lieu de celle de l'époque.
- `community.survival` cumule la fatigue et l'annonce dans le prompt.
- Tests : `tests/test_mod_journal.py`.
