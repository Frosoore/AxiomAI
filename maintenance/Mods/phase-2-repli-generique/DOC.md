# Mods de secours génériques (TICKET-128)

- `mod.toml` : `[ordering] fallback_for = ["role"]`, le rôle devant aussi figurer dans `provides`.
- Le mod est chargé quand aucun autre mod chargé ne fournit le rôle : au démarrage, après un échec de chargement, une faute ou une désactivation à chaud.
- Jamais contre un choix explicite de l'utilisateur, ni en mode sans échec. Un mod en faute ou en échec ne revient pas.
- Plusieurs secours : ordre de l'utilisateur, puis le suivant si le premier échoue.
