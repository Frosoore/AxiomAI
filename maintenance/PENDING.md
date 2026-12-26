# PENDING — tickets ouverts

> Règle de vie du fichier : un ticket **terminé** part dans `DONE.md` (trace condensée) et **disparaît d'ici**, index compris.
> Liste revue et nettoyée le 2026-12-25, avant la fusion de la 1.0 bêta. Les anciens textes complets sont dans l'historique git.

## Index

| N° | Titre | Importance |
|---|---|---|
| TICKET-062 | Sortie de la 1.0 bêta : essais sur de vraies machines, puis annonce | **haute** |
| TICKET-069 | Windows sur une vraie machine (reprend le 070) | **haute** |
| TICKET-176 | Installateurs : `.exe` Windows, paquets Linux | moyenne |
| TICKET-173 | Consignes assez courtes pour une petite IA locale | moyenne |
| TICKET-169 | Restes de la relecture hostile : récit, comptes, mods | moyenne |
| TICKET-171 | Fonctions à enrichir : monde hors champ, compagnon, sons | moyenne |
| TICKET-161 | Long livre de lore SillyTavern en anglais, joueur français | moyenne |
| TICKET-017 | `major_event_description` demandé à l'IA, jamais lu | mineure |
| TICKET-174 | Petites finitions d'interface et de textes | mineure |
| TICKET-175 | Magasins de mods : suites possibles | mineure |
| TICKET-154 | `workers/` hors du mod de l'interface de bureau | mineure |
| TICKET-156 | Outils pour développeurs de mods annoncés et absents | mineure |
| TICKET-059 | Tests capricieux (reprend le 067) | mineure |
| TICKET-085 | Recherche par mots-clés : lecture complète à chaque demande | très basse |

Gelé par l'utilisateur : le multijoueur. Plus tard : son magasin de mods, sur son serveur.

---

## TICKET-062 — Sortie de la 1.0 bêta

Prêt : version `1.0.0b1`, paquet PyPI construit et vérifié, GIF, articles, dev update, textes d'annonce et ordre des étapes
(`site/christmas-update/ANNONCES.md`).

À essayer pour de vrai avant ou juste après l'annonce :
- Windows (TICKET-069) ; Ollama, LM Studio, KoboldCpp ; Claude, OpenAI et Gemini avec une vraie clé ;
- Firefox, Safari, un vrai téléphone ; un Mac ;
- une partie menée jusqu'à une fin ; la mort en Hardcore avec une vraie IA (jouée seulement avec l'IA simulée).

Après les fêtes : retirer le chapeau du logo, c'est le groupe `christmas-hat` de `assets/icon.svg` et `landing/assets/icon.svg`.

## TICKET-069 — Windows sur une vraie machine

Essayé en juin (lancement et corrections de fichiers bloqués), pas depuis la refonte. Reporté après la sortie de la bêta (utilisateur, 2026-12-26).
Dans l'ordre :
1. `run.bat` sur un ordinateur neuf, Python 3.11 à 3.13 (fins de ligne du script, faux Python du Store Windows) ;
2. premier téléchargement du modèle de recherche ; s'il manque « Visual C++ Redistributable », le message doit le dire ;
3. un tour complet, l'atelier, Aide puis Diagnostic, un mod installé depuis un fichier et depuis un magasin ;
4. éditions Windows « N », sans lecteur multimédia : la fenêtre doit s'ouvrir quand même.

## TICKET-176 — Installateurs (demandé le 2026-12-26, après la sortie de la bêta)

`.exe` pour Windows (menu Démarrer, désinstallation), `.deb`, `.rpm`, paquet Arch et AppImage, fabriqués par GitHub Actions et joints à
chaque version. Inclure un Python complet et non un seul programme fondu : les essais des mods lancent `sys.executable`. Les parties sont
déjà rangées hors du programme. Sans signature payante, Windows affichera « éditeur inconnu ». Pas de mise à jour automatique au début.

## TICKET-173 — Consignes assez courtes pour une petite IA locale

En Léger, Myria demande encore 6 000 à 8 000 tokens par tour : trop pour une IA réglée sur 8 192. La moitié du texte envoyé est ce
que l'auteur a écrit ; le raccourcir toucherait au monde. Piste : un résumé court du monde, écrit une fois.
Le créateur de mods IA ne déclare pas encore d'options pour ses mods.

## TICKET-169 — Restes de la relecture hostile

Récit et comptes :
- une promesse trahie oubliée une fois sur trois ; une action qui coupe une discussion (dormir) ignorée environ une fois sur dix ;
- le déplacement raconté sans la carte dépend de l'IA ; la seconde lecture le rattrape souvent ;
- le narrateur parle parfois à la place du joueur ; une partie anglaise passée au chinois au tour 11 (vu une fois) ;
- secrets par étapes et gains définis par l'univers ; `Proof` (Eleven Minutes) et `Warmth` (Kettle Station) bougent parfois trop peu ;
- un sac créé en y rangeant un objet n'apparaît pas dans les comptes du tour ; annuler un voyage remet le lieu mais pas l'heure.

Sauvegardes : dix copies de secours peuvent peser 160 Mo sur une très longue partie ; la liste des vieux tours corrigés à relire se perd
si l'application est fermée avant.

Mods : service officiel de dé ; essai montrant « après N tours, X vaut Y » ; un mod dont la table `custom` n'a pas de colonne
`turn_id` ne suit pas le retour en arrière quand il est absent ; même mod en dossier et en `.axmod` dit « modifié ».

## TICKET-171 — Fonctions à enrichir

- **Monde hors champ** : vrai dosage de la tension (deux crans réels), nouvelles et rumeurs visibles.
- **Personnages** : ce qu'ils pensent les uns des autres.
- **Compagnon** : peu présent à l'écran ; `Mental_Models` reste vide.
- **Sons** : le code est là, aucun son n'est fourni ; le curseur reste caché.
- **Atelier** : vitesse, durée des chemins et rencontres de `map.toml` absentes de l'écran.

## TICKET-161 — Long livre de lore SillyTavern en anglais, joueur français

Les livres de 6 000 caractères au plus sont envoyés en entier. Un plus long garde le filtre par mots-clés : avec des mots anglais et un
joueur français, ses fiches ne sont jamais données. Piste : traduire les mots-clés à l'import, ou accepter les fiches proches par le sens.

## TICKET-017 — `major_event_description` jamais lu

`mods/axiom.time/time_prompts.py` demande ce champ à l'IA et personne ne le lit. L'utiliser (un événement majeur fait bouger le
monde) ou cesser de le demander.

## TICKET-174 — Petites finitions

- Clés de texte inutilisées dans `core/locales/` ; la référence Python du moteur est en anglais (textes tirés du code).
- Genres des modèles de stats en anglais (`axiom/presets.py`) ; « tu » et « vous » mélangés dans l'aide : à revérifier.
- Réglages d'illustration : image d'essai d'un pixel. Site : une image demandée pour rien à chaque tour (404).
- `axiom mod generate` ne propose pas de modifier un mod existant.
- Un monde créé par les cinq questions avant le 2026-12-25 appelle encore le joueur « Le joueur ».

## TICKET-175 — Magasins de mods, suites possibles

Prévenir qu'une mise à jour existe ; installer d'un coup les mods dont un autre a besoin (ils sont seulement nommés) ; signature.

## TICKET-154 — `workers/` hors du mod de l'interface de bureau

Ces fichiers ne servent qu'à Qt mais sont à la racine. Déplacement mécanique, large.

## TICKET-156 — Outils pour développeurs de mods

Détection d'état caché en mode dev (`Mods/DOC.md` §5.3), inspecteur de prompt par mod, mesure du coût des crochets (§12, facultatifs).

## TICKET-059 — Tests capricieux

`test_generation_cancel.py::test_registre_cancel_active_generations` échoue parfois quand la machine est chargée.
`pytest tests/` d'un seul bloc peut planter quand un test charge le son de Qt avant PyTorch : lancer `bash test.sh`, qui les sépare.

## TICKET-085 — Recherche par mots-clés

`axiom/memory.py::query` relit tout le corpus à chaque demande, même quand l'index est gardé. À ne faire que si une mesure le justifie.
