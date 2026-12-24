# CHANGELOG — Relecture hostile du 2026-12-24

La liste complète, avec ce qui reste ouvert, est dans `TODO.md`.

## Lot 1 — univers et partage
Enregistrer un univers ne supprime plus rien d'inconnu, ne renomme plus les types, garde les paramètres
des stats et les conditions imbriquées ; deux univers ne peuvent plus partager un nom ; `pack` et
`compile` ne touchent plus aux parties et ne publient plus de copies privées.
Tests : `tests/test_review_universe_files.py`.

## Lot 2 — parties, sécurité, écran de jeu du bureau
- **Parties** : un tour en cours est abandonné si la partie recule entre-temps ; modifier un message
  remet la partie en place si l'IA échoue (`Session.replace_player_message`, web et bureau) ; une
  correction garde les dates du lore et ne change pas le présent ; les personnages canonisés suivent les
  retours en arrière et les copies (événement `canon_entity`) ; le mode sans échec suit les données des mods
  officiels ; un `settings.json` illisible est gardé en `settings.json.unreadable`.
- **Web** : une page qui montre une autre partie que celle ouverte est refusée (409) ; une requête
  incomplète est refusée (400) au lieu de tout effacer.
- **Sécurité** : un univers ne lit que son dossier ; un autre site ne peut plus appeler l'API en lecture ;
  le texte de l'IA ne peut plus ajouter d'attribut à une balise.
- **Bureau** : mort Hardcore appliquée ; quitter pendant un tour l'abandonne ; rien d'autre ne démarre
  pendant un tour ; l'écran de chargement a une sortie en cas d'erreur.
Tests : `tests/test_review_saves.py`, `tests/test_review_universe_content.py`, `tests/test_review_game_screen.py`.
