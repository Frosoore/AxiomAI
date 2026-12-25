# Carte en jeu (TICKET-171, point 1) — ce que l'interface attend du moteur

## À faire par le compte 1

Rien. Les cinq points ci-dessous sont faits par le compte 1 (`d67cb94`), et l'écran par le compte 2 sur le bureau et le site.

Reste au compte 2 : `[travel]`, `minutes` et `[[encounters]]` n'ont pas encore d'écran dans le studio.

1. **Une vue de la carte pour les interfaces** (gênant). Une seule fonction du moteur, lue par le bureau et le site, sans
   logique de jeu dans l'interface. Pour une partie et un tour :
   - lieux : identifiant, nom traduit, échelle, parent, `x`, `y`, état (`ici`, `visité`, `entendu`, sinon absent) ;
     pour un lieu « entendu », ni description ni voisins : la carte ne doit pas révéler un secret de l'univers ;
   - chemins : départ, arrivée, distance, durée en minutes, seulement si une extrémité est visitée ;
   - lieu du joueur, personnages présents que le joueur connaît.
2. **Lieux découverts** (gênant). Rien ne les garde aujourd'hui. À déduire des changements de `Location` déjà dans
   `Event_Log`, pour suivre sans code le retour en arrière, la copie et l'export. « Entendu » : lieu voisin d'un lieu
   visité, ou nommé dans le récit. Une partie commencée avant doit s'ouvrir avec ses lieux déjà visités.
3. **Durée de voyage** (gênant). `mods/axiom.world/main.py:302` n'écrit la distance que dans une note, après la réponse de
   l'IA ; `mods/axiom.time/main.py:240` l'utilise comme simple description. Attendu : durée = distance / vitesse, vitesse
   réglable par univers (défaut proposé : 4 km/h à pied), appliquée à `elapsed_minutes` même si le narrateur dit autre
   chose. `distance_km` est un entier et vaut 0 entre deux pièces : prévoir un minimum (5 minutes, réglable) ou une durée
   propre au chemin (`minutes = 15`).
4. **Voyager d'un clic** (gênant). L'interface envoie une action ordinaire (« Je vais à Lowtown ») et l'identifiant du lieu
   voulu. Le moteur garantit l'arrivée, ou une raison racontée de ne pas arriver. Destination sans chemin direct : suivre
   le plus court chemin entre lieux connus, ou refuser avec une raison affichable.
5. **Rencontres en route** (mineur). À déclarer dans l'univers, par chemin ou par zone : probabilité et texte. Tirage
   reproductible après un retour en arrière. Un trajet interrompu laisse le joueur au dernier lieu atteint.

## Fait vérifié dans les univers livrés

| Univers | Lieux | Chemins à 0 km | Lieux superposés (mêmes `x`, `y`) |
|---|---|---|---|
| Myria | 22 | 22 sur 60 | aucun |
| Kettle_Station | 12 | 22 sur 26 | 3 |
| Eleven_Minutes | 12 | 26 sur 30 | 3 |
| Small_Repairs | 11 | 18 sur 28 | 3 |

Chaque lieu a au moins un chemin.

L'interface devra donc écarter elle-même les points trop proches, et ne pas se fier à `x`/`y` pour dessiner un relief.

## Essayé, et marche

Lieux superposés écartés, secrets de l'univers absents de la carte, voyage d'un clic, refus expliqué, téléphone
(`tests/test_qt_game_screen.py`, `tests/test_web_clarity.py`).

## Pas essayé

Aucune partie avec une vraie IA.
