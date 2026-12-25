# Bureau (TICKET-157), et mêmes écrans sur le site

Maquettes validées par l'utilisateur le 25/12/2026 : style d'Axiom gardé, mêmes mots que le site, aucune fonction perdue.

## À faire par le compte 1

1. **Un événement de règle s'efface dans le studio du site** (à vérifier, gênant). Sur le bureau, afficher une règle puis
   enregistrer effaçait `event = "Player_Death"` : le joueur ne mourait plus. Corrigé au bureau (`4c3acc9`). Le site garde
   l'événement ; aucun correctif attendu dans `axiom/`, mais `axiom check` pourrait signaler un `trigger_event` sans `event`,
   pour les univers abîmés avant ce correctif. À faire par le compte 1.
2. **Noms et descriptions des mods officiels trop techniques** (gênant). « Inventaire Imbriqué Émergent », « Distillation
   symbolique des faits, croyances et modèles mentaux » : c'est ce que lit le joueur dans la fenêtre des mods. Attendu :
   « Inventaire », « Souvenirs de l'histoire », une phrase sur ce que cela change au jeu. Traductions de chaque mod. À faire
   par le compte 1.
3. **Le terminal ne montre pas les comptes du tour** (mineur). `session.turn_changes()` n'est pas lu par
   `axiom/cli/play.py`. Attendu : une ligne sous le récit, et une commande pour décocher. À faire par le compte 1.
4. **`mods/axiom.options/ui/options_tab.py` a été habillé par le compte 2** (information) : cartes de profils,
   interrupteurs. Ce que l'onglet lit et rend n'a pas changé.

## Ce qui a changé

| Écran | Bureau | Site |
|---|---|---|
| Accueil, nouvelle partie | refaits, « Reprendre » en premier | déjà faits |
| Jeu | place au récit, le reste sous « Plus » ; annuler un tour | comptes du tour, à corriger d'un clic |
| Carte | petite carte, grande carte, durée du trajet, voyage d'un clic | pareil, et sur téléphone |
| Réglages | liste à gauche, recherche, profils en cartes | onglet « Performances » ajouté |
| Mods | rangés par groupe, un interrupteur par mod, technique replié | pareil |
| Studio | dix pages à gauche, liste et fiche au lieu d'un tableau, règle lue en une phrase | pas touché |

Les anciens tableaux du studio restent, par « En tableau ».

## Essayé, et marche

- Chaque écran regardé en 1366×800, et accueil, jeu et studio en 1000×680 ; le site aussi à la taille d'un téléphone.
- Parcourir toutes les fiches du studio ne change pas le monde ; l'ordre, les minimums, les mots-clés et les conditions
  groupées sont gardés.
- Voyage refusé : la raison est affichée, le texte reste, et renvoyé il devient une action ordinaire.
- Tests : `tests/test_qt_game_screen.py`, `test_qt_menus.py`, `test_qt_studio.py`, `test_web_clarity.py`.

## Pas essayé

- Un vrai écran Windows ou macOS, un écran à forte densité, un lecteur d'écran.
- Un voyage raconté par une vraie IA.
- Les fiches du studio avec un monde de plusieurs centaines d'éléments.
