# TODO — Mods sans code (DOC §6 et §11, TICKET-152)

- [x] `data/` lu : `lore/`, `stats/definitions.toml`, `rules/`, `prompts/`, au format des univers
- [x] Appliqué à toutes les parties ; l'univers gagne sur le même identifiant, puis le premier mod de l'ordre
- [x] À chaud : à l'ouverture d'une partie et au tour suivant une activation
- [x] Valeur de départ d'une jauge (`parameters.start`), aussi pour les univers
- [x] `axiom mod new --type content` ; erreurs expliquées par `validate` et `test` ; un mod vide est signalé
- [x] Le créateur de mods par IA préfère un mod sans code quand il suffit
- [x] Objets, personnages, lieux, événements ; `start` = là où commence le joueur
- [ ] Le chat minimal ne lit pas les consignes (il ne lit aucune section de prompt)
- [ ] Essai avec une vraie IA
