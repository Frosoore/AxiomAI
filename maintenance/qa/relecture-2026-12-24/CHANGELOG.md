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

## Lot 3 — le jeu se trompait
- **Récit** : le texte entre crochets, accolades ou blocs reste dans l'histoire ; une fin en `*…*`, `…`
  ou `」` n'est plus coupée ; une réponse vide ou en erreur n'est plus enregistrée comme un tour.
- **IA** : Stop agit sur tous les fournisseurs ; la température et le top-p d'un univers sont utilisés ;
  le modèle choisi pour les faits est respecté ; le créateur de mods demande une réponse assez longue.
- **Régénérer** : même monde, même personnage, même compagnon et mêmes valeurs qu'au moment du tour.
- **Objets** : noms de tous les alphabets ; sortir d'un sac, poser, donner.
- **Monde** : guérison lente prise en compte ; le chroniqueur voit les valeurs de départ et n'en invente
  plus ; un mot n'entre plus dans une valeur chiffrée ; une note de lore répétée remplace l'ancienne.
- **Myria** : tous les chemins vont dans les deux sens ; `Demeanor`, `Stance`, `Influence` déclarés.
- **Cartes SillyTavern** : champs vides acceptés, prénom du joueur dans le premier message.
Tests : `tests/test_review_play.py`.

## Lot 4 — mods, outils et web
- **Mods** : `mods pack .` ne s'emballe plus lui-même ; une mise à jour remplace vraiment un mod posé à la
  main (l'ancien dossier est renommé, jamais supprimé) ; un nom inconnu est refusé ; un mod impossible à
  démarrer dit pourquoi ; la liste des mods arrêtés en même temps est la vraie.
- **Univers** : fichiers écrits par le Bloc-notes acceptés ; un fichier mal encodé donne une erreur au lieu
  de masquer la bibliothèque ; `axiom play x.axiom` reprend la copie déjà installée ; un import raté ne
  laisse rien.
- **Mémoire** : la case « reranker » agit enfin (à l'ouverture d'une partie). Le modèle est téléchargé la
  première fois ; jamais essayé ici, faute de réseau.
- **Bureau** : contenu des sacs et calendrier de l'univers dans le panneau.
- **Images** : une image dessinée pendant un retour en arrière est jetée.
- **Web** : le texte tapé revient si le tour échoue ; une coupure est signalée ; connexions de la carte
  supprimables ; options d'une question tapées en texte ; maximum de choix ; « Parcourir » remplit le bon champ.
- **Terminal** : une seule ouverture affichée quand un univers en propose plusieurs (TICKET-151).
Tests : `tests/test_review_mods_tools.py`. Les corrections de `web/app.js` n'ont pas de test automatique :
partie web rejouée avec une fausse IA, et texte non perdu, coupure, carte et messages essayés dans un navigateur.

## Lot 5 — documentation et tests
- **Commandes et exemples** : README, démarrage rapide, guides, architecture et feuille de route du site
  corrigés ; les exemples qui échouaient sont remplacés.
- **Site de la doc** : construit ici avec Sphinx, en anglais et en français, comme en ligne (`-W`). La
  construction échouait (7 avertissements) : la mise en ligne aurait été bloquée à la fusion. Corrigé.
  Guide des mods et accueil retraduits en français ; 37 paragraphes d'autres guides restent en
  anglais sur la version française (TICKET-159).
- **Tests creux** : 11 tests repris, puis vérifiés en cassant exprès une copie du code : chacun échoue bien.
- **Promesses de la vision** protégées par `tests/test_mod_promises.py` : régénérer ne rejoue pas les effets
  des mods, les données d'un mod éteint reviennent, aucun mod officiel ne modifie le code d'un autre.
- **Non touché** : deux phrases de `maintenance/Mods/DOC.md` (document validé par l'utilisateur, son accord
  est attendu) : §10.6 (les mods actifs fournissent leurs consignes à la régénération) et `--safe-mode`
  (démarre avec les mods de secours officiels, pas « sans aucun mod »).
