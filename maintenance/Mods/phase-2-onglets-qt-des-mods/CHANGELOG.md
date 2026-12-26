# CHANGELOG — Onglets Qt des mods

## 2026-12-24
- `mods/axiom.ui.qt/ui/mod_widgets.py` : `ModTabs` place les onglets des mods. `settings_dialog.py` passe de 1393 à environ 555 lignes.
- Un onglet de réglages peut enregistrer les réglages propres à son mod (`mod_settings`). Avant, ils étaient perdus.
- Bugs corrigés : « Parcourir les modèles » plantait ; une partie du Studio restait en anglais malgré des traductions existantes (test `in tr("ready")`, toujours faux).
- Tests : `tests/test_qt_mod_tabs.py`. Les anciens tests passent par `dialog.mod_tab(...)`.
