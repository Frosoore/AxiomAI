# TODO — Relecture hostile du travail du 2026-12-24

25 points relevés, triés un par un.

- [x] 1, 13 : activer un mod pendant qu'un mod de secours tourne ne retire plus ce secours
- [x] 2 : une création de table qui valide elle-même ne bloque plus la sauvegarde
- [x] 3, 9, 24 : `ctx.journal` relit toujours le journal, sans cache, et accepte tout JSON
- [x] 4, 5, 19 : `collect_intents` (tables prêtes avant, mod fautif éteint, action modifiée signalée)
- [x] 6, 7, 23 : rechargement et fonctions `@patchable`, refus pendant un tour
- [x] 10, 17 : onglets Qt fautifs
- [x] 11, 12 : copies de secours jamais écrasées, échec annoncé (Qt, ligne de commande)
- [x] 14, 15 : raison affichée quand un mod ne démarre pas ; mode Compagnon caché sans son mod
- [x] 16 (en partie) : le fournisseur d'un autre mod n'est plus écrasé à l'enregistrement
- [x] 18, 21, 25
- [ ] 12 : aucune purge des vieilles copies (décision de l'utilisateur)
- [ ] 16 : ouvrir l'onglet « LLM » ou « Cloud » suffit à changer de fournisseur (comportement ancien)
- [x] 12 : le web n'annonce pas l'échec de la copie
- [x] 22 : `Timeline` encore lue en SQL direct dans `workers/db_tasks.py` et `main_web.py`

Écartés : 8 (l'API des mods n'est pas encore publiée), 20 (prévenir sans changement réel est sans danger).
