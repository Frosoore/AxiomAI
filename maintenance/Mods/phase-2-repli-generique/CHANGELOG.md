# CHANGELOG — Mods de secours génériques

## 2026-12-24
- `[ordering] fallback_for` remplace la promotion en dur d'`axiom.minimal_chat` dans `axiom/kernel/loader.py`.
- Changements de comportement : un secours tombé en faute n'est plus rechargé ; si un autre mod fournit encore le rôle, aucun secours n'est chargé ; en cas d'échec d'un secours, le suivant est essayé.
- Un test existant (`test_lot2_k2…`) crée un faux `axiom.minimal_chat` : son `mod.toml` déclare maintenant `fallback_for`.
