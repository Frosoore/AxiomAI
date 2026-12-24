# CHANGELOG — Activer un mod sans relancer

## 2026-12-24
- Activer un mod recalcule le modpack comme au lancement, puis ne charge que ce qui manque. Les mods déjà actifs ne sont pas rechargés.
- Un mod installé depuis le lancement peut aussi démarrer.
- Un mod qui a planté attend le prochain lancement.
- Web : `/api/mods/toggle` répond `now`, `restored`, `next_launch`, `failed` ou `not_loaded`.
- Tests : `tests/test_hot_enable.py`.
