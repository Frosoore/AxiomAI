# Quand ça ne va pas

Premier réflexe : menu **Aide**, puis **Diagnostic…**. Il vérifie tout et dit quoi corriger. Son rapport peut être partagé :
il ne contient ni vos clés ni vos histoires.

## L'IA ne répond pas

Appuyez sur **Tester la connexion** dans les paramètres. Le message donne la cause ; le plus souvent :

| Cause | Que faire |
| --- | --- |
| Mauvaise clé | Copiez-la de nouveau depuis le site du service, sans espace |
| Plus de crédit, ou limite atteinte | Rechargez, attendez, ou changez de modèle |
| L'IA locale est fermée | Démarrez Ollama ou LM Studio, puis réessayez |
| Modèle inconnu | Choisissez-le dans la liste au lieu de taper son nom |

Votre tour n'est pas perdu : quand l'IA est revenue, **Réessayer** le joue.

## L'histoire

- __Elle oublie ce qui s'est passé.__ Vérifiez que la mémoire est allumée dans les paramètres. Avec une IA locale, chargez le
  modèle avec au moins 16 384 tokens de contexte.
- __Elle compte mal, ou ignore vos consignes.__ Un meilleur modèle change presque tout. En attendant, décochez ce qui est
  faux sous la réponse.
- __Elle répond dans la mauvaise langue.__ Choisissez votre langue dans les paramètres, puis commencez une nouvelle partie.
  Certains petits modèles ne parlent bien que l'anglais.
- __Elle décide à votre place.__ Annulez le tour et écrivez plus précisément. Si cela revient souvent, ajoutez une
  consigne : « ne décide jamais de ce que mon personnage dit ou fait ».

## C'est lent ou cher

Choisissez le profil **Léger** : bien moins de texte est envoyé à chaque tour. Avec une IA locale, prenez un modèle plus
petit. Le premier tour d'une partie est toujours le plus lent.

## Axiom ne démarre pas

- __« Python not found »__ : installez Python, et sous Windows cochez « Add python.exe to PATH ». Ouvrez ensuite une
  nouvelle fenêtre.
- __La fenêtre se referme aussitôt sous Windows__ : ouvrez le dossier, tapez `cmd` dans la barre d'adresse, puis `run.bat` :
  le message reste affiché.
- __Sous Linux, une erreur parle de « xcb »__ : `sudo apt install libxcb-cursor0`.
- __Il ne démarre plus depuis que vous avez ajouté un mod__ : le mode de secours ne charge aucun des mods ajoutés.
  `bash run.sh --safe-mode` (Windows : `run.bat --safe-mode`), puis éteignez le mod.
- __La page du navigateur ne s'ouvre pas__ : `bash run.sh --web 8010` passe par une autre porte.

## Ne rien perdre

Copiez le dossier `AxiomAI` de votre dossier personnel : vos mondes, vos parties et vos mods y sont. Avant un choix risqué
dans une partie, dupliquez-la depuis la liste des parties.

## Demander de l'aide

Sur [Discord](https://discord.gg/ttyjqvX3tp), ou sur [GitHub](https://github.com/Frosoore/AxiomAI/issues). Dites ce que vous avez
fait, ce que vous attendiez et ce qui s'est passé, et joignez le rapport du diagnostic. Ne partagez jamais vos clés.
