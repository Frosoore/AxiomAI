# TODO — Relecture hostile de tout le code (12 relecteurs, 2026-12-24)

Chaque ligne a été prouvée par un script ou un tracé complet. Ordre : perte de données, puis jeu faux, puis le reste.

## A. Parties et univers abîmés
- [x] A1 Studio et web : Myria impossible à enregistrer (lieux enfants insérés avant leur parent)
- [x] A2 Studio : une entité d'un type personnalisé devient « joueur » à l'enregistrement
- [x] A3 Studio : paramètres d'une stat perdus, maximum 100 inventé
- [x] A4 Enregistrer un univers-dossier supprime les fichiers inconnus (README, images) et les entités inactives
- [x] A5 Univers du même nom : l'un écrase l'autre, ou partage puis efface ses parties
- [x] A6 `pack` / `compile` effacent les parties enregistrées dans le cache de l'univers
- [x] A7 `pack` publie les copies de secours (parties privées)
- [x] A8 Rewind ou fork en mode sans échec : données des mods ignorées
- [x] A9 Corriger une partie re-date tout son lore ; le rewind suivant l'efface
- [x] A10 Rewind pendant un tour (bureau) : trou dans l'historique
- [x] A11 settings.json illisible remplacé par les réglages par défaut (clés perdues)
- [x] A12 Web : suppressions du Studio qui reviennent
- [x] A13 Web : une action part sur la dernière partie chargée, pas celle de l'onglet
- [x] A14 Web : modifier un message perd la suite si l'IA échoue
- [x] A15 Web : requête incomplète = tout effacer (rewind, studio, personas)
- [x] A16 Studio : conditions imbriquées d'une règle détruites
- [x] A17 Studio : carte (renommage, positions, distance, connexion en double)
- [x] A18 Studio : onglet Fichiers périmé, écrase l'enregistrement
- [x] A19 Populate : valeurs de l'IA non vérifiées, contenu perdu ou univers qui ne compile plus
- [x] A20 Personnages canonisés gardés après un rewind ou dans un fork
- [x] A21 Correction « au tour N » qui écrase la suite
- [x] A22 Web : l'aperçu de Populate écrit déjà dans l'univers

## B. Le jeu se trompe
- [ ] B1 Texte entre crochets ou accolades supprimé du récit
- [ ] B2 Réponse vide ou erreur en plein texte : tour validé avec le message du joueur comme récit
- [ ] B3 Bouton Stop sans effet sauf Gemini
- [ ] B4 Objets nommés en russe, chinois, japonais : tous confondus
- [ ] B5 Sortir un objet d'un sac, le poser, le donner : refusé
- [ ] B6 Correction d'objet vers un conteneur : plantage
- [ ] B7 Guérison lente jamais appliquée sur des tours courts
- [ ] B8 Chroniqueur : ne voit pas les stats de départ, en invente
- [ ] B9 Lore créé par l'IA dupliqué et toujours envoyé
- [ ] B10 Régénération sans le monde, le personnage ni le compagnon
- [ ] B11 Fins de phrases coupées (`*`, `…`, `」`)
- [ ] B12 Texte dans une stat numérique : le mod monde s'arrête
- [ ] B13 Mémoire vivante : tours jamais lus si l'intervalle dépasse 6
- [ ] B14 Réglage « modèle pour les faits » ignoré
- [ ] B15 Température et top-p d'un univers sans effet
- [ ] B16 Créateur de mods limité à 1024 mots-machine
- [x] B17 `Session.load` lit l'ancienne partie
- [ ] B18 Myria : carte à sens unique ; trois stats jamais déclarées
- [ ] B19 Cartes SillyTavern : `{{user}}` affiché tel quel, champs vides, univers à moitié créé
- [ ] B20 Affichage du bureau coupé si un morceau commence par `{`
- [x] B21 Souvenirs ignorés dès qu'un message court (« oui ») s'y retrouve

## C. Sécurité
- [x] C1 Un univers importé peut lire n'importe quel fichier du disque
- [x] C2 Un site web ouvert peut lancer les tests ou l'IA du joueur
- [x] C3 Web : un texte de l'IA ou d'une carte importée peut exécuter un script (vol des clés)

## D. Mods et outils
- [ ] D1 `mods pack .` se met lui-même dans l'archive sans fin (et `pack`)
- [ ] D2 `preset` garde un choix explicite sur le chat minimal
- [ ] D3 Mise à jour d'un mod posé à la main : l'ancienne version reste chargée
- [ ] D4 Messages faux à l'activation et à la désactivation
- [ ] D5 Emplacement de l'IA qui change de règle après un aller-retour de `axiom.turn`
- [ ] D6 `mods enable` d'un nom inconnu annonce un succès
- [ ] D7 Journal d'erreurs effacé par la session suivante
- [ ] D8 Un fichier mal encodé masque toute la bibliothèque ; BOM ignoré
- [ ] D9 `play x.axiom` installe une copie à chaque fois ; import raté laissé en place
- [ ] D10 `list_saves` compte les fichiers temporaires
- [ ] D11 Case « reranker » sans effet ; aide mal désinstallée
- [ ] D12 Web : valeur du mauvais type = connexion coupée ; aperçu Populate laissé dans la bibliothèque
- [ ] D13 Bureau : partie supprimée qui revient, annuler l'import, panneau vide, objets dans les sacs, calendrier
- [ ] D14 Illustration écrite après un rewind
- [ ] D15 Web : options d'une question en texte libre, qui bloquent une nouvelle partie
- [ ] D16 Web : « Parcourir » les modèles remplit le mauvais champ
- [ ] D17 Web : connexions de la carte impossibles à supprimer, aide fausse
- [ ] D18 Web : tension 0 enregistrée 0,5 ; choix multiples sans maximum ; « Régénérer » mort au tour 0
- [ ] D19 Web : texte tapé perdu si le tour échoue ; messages effacés aussitôt ; coupure de flux muette

## E. Documentation
- [ ] E1 21 phrases fausses (README, guides, architecture, site)

## F. Tests qui rassurent à tort
- [ ] F1 10 tests qui passent même si la fonction est cassée
- [ ] F2 Promesses de la vision sans test : régénération sans effets des mods, données dormantes, aucun patch officiel

## G. Écran de jeu du bureau
- [x] G1 Mort en Hardcore jamais appliquée ; supprime l'univers si la partie est dedans
- [x] G2 Tour encore en cours après retour à l'accueil : versé dans la partie suivante, ou plantage
- [x] G3 Curseur de verbosité pendant un tour : chat effacé, numéros décalés
- [x] G4 Régénérer deux fois : plantage ; retour forcé à l'écran de jeu
- [x] G5 Panneau latéral de la partie précédente à l'ouverture
- [x] G6 Erreur de chargement : écran d'attente sans issue
- [x] G7 Fenêtre figée : IA appelée au moment du clic
- [x] G8 Mémoire utilisée même mod éteint ; action du héros effacée du chat ; « Régénérer » mort au tour 0 ; volume remis à 50 %
