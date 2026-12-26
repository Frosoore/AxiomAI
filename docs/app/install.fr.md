# Installer Axiom et connecter une IA

Axiom tourne sur votre ordinateur : Windows, macOS ou Linux. Il faut deux choses : Axiom, et une IA qui raconte
l'histoire. Comptez une vingtaine de minutes, surtout de l'attente.

:::{note}
La 1.0 bêta n'a pas encore été essayée sous Windows. Si quelque chose vous bloque, [dites-le-nous](https://github.com/Frosoore/AxiomAI/issues) : ce sera corrigé en premier.
:::

## Installer

### 1. Python

Axiom a besoin de Python 3.11, 3.12, 3.13 ou 3.14. Il ne marche pas encore avec la 3.15 : sur python.org, choisissez la 3.14 dans
la liste. Plusieurs versions peuvent être installées côte à côte.

- __Windows__ : téléchargez-le sur [python.org](https://www.python.org/downloads/) et, au premier écran de l'installation,
  cochez « Add python.exe to PATH ».
- __MacOS__ : téléchargez-le sur [python.org](https://www.python.org/downloads/), ou `brew install python`.
- __Linux__ (Ubuntu, Debian…) : `sudo apt install python3 python3-pip python3-venv libxcb-cursor0`

### 2. Axiom

Sur [la page du projet](https://github.com/Frosoore/AxiomAI), appuyez sur « Code », puis « Download ZIP », et décompressez
le fichier où vous voulez. Si vous utilisez git : `git clone https://github.com/Frosoore/AxiomAI.git`.

### 3. Démarrer

- __Windows__ : double-cliquez sur `run.bat` dans le dossier.
- __MacOS et Linux__ : ouvrez un terminal dans le dossier et tapez `bash run.sh`.

Le premier démarrage installe tout ce qu'il faut : plusieurs minutes, environ 1 Go. Les suivants sont rapides.

Vous préférez jouer dans votre navigateur ? `bash run.sh --web` (Windows : `run.bat --web`) y ouvre le même jeu, avec les
mêmes mondes et les mêmes parties. `--cli` fait jouer dans le terminal.

## Connecter une IA

Axiom ne contient pas d'IA : c'est vous qui la choisissez. Ouvrez les paramètres et prenez l'un des deux chemins.

| | En ligne | Sur votre ordinateur |
| --- | --- | --- |
| Prix | Quelques centimes par partie, parfois gratuit | Gratuit |
| Machine | N'importe laquelle | Une carte graphique récente, ou beaucoup de mémoire et de patience |
| Vos histoires | Sont envoyées au service choisi | Ne sortent jamais de chez vous |
| Pour commencer | Le plus simple | Un peu plus long |

### En ligne

1. Choisissez un service : Google Gemini, Anthropic Claude, OpenAI, OpenRouter, Venice ou Fireworks. Tout autre service
   qui fonctionne comme OpenAI convient aussi : donnez son adresse dans la page de l'IA locale.
2. Créez une clé sur son site. Une clé est un long mot de passe qui permet à Axiom de parler au service. Ne la donnez à
   personne.
3. Collez-la dans Axiom, choisissez un modèle, appuyez sur **Tester la connexion**, puis sur **Enregistrer**.

Pour donner une idée, une de nos parties de quarante tours avec un petit modèle en ligne a utilisé environ
900 000 tokens (l'unité dans laquelle ces services comptent le texte) et coûté environ 13 centimes de dollar. Un grand modèle peut coûter dix à cinquante
fois plus : fixez une limite de dépense sur le site du service.

### Sur votre ordinateur

Le plus simple est [Ollama](https://ollama.com) :

1. Installez-le, puis tapez `ollama pull llama3.2` dans un terminal. Ce modèle demande environ 4 Go de mémoire libre.
2. Démarrez Axiom : il n'y a rien à régler. Appuyez sur **Tester la connexion** pour en être sûr.

LM Studio, llama.cpp et KoboldCpp marchent aussi. Donnez leur adresse à Axiom : souvent `http://localhost:1234/v1`,
`http://localhost:8080/v1` et `http://localhost:5001/v1`.

:::{warning}
Chargez le modèle avec un __contexte__ d'au moins 16 384 tokens. C'est la quantité de texte que l'IA peut lire d'un
coup ; en dessous, elle oublie le début de l'histoire. Cela se règle dans le logiciel de l'IA, pas dans Axiom.
:::

Un petit modèle raconte une histoire passable, mais il compte souvent de travers et oublie les consignes. Si le résultat
vous déçoit, essayez un modèle en ligne avant de juger Axiom.

## Où sont vos fichiers

| | Windows | macOS et Linux |
| --- | --- | --- |
| Mondes, parties, mods | `AxiomAI` dans votre dossier utilisateur | `~/AxiomAI` |
| Réglages et clés | `%APPDATA%\AxiomAI` | `~/.config/AxiomAI` |

Pour tout sauvegarder, copiez le premier dossier. Le second contient vos clés : ne le partagez pas.

## Mettre à jour, désinstaller

- __Mettre à jour__ : téléchargez de nouveau le projet et décompressez-le dans un nouveau dossier, ou `git pull`. Vos
  mondes et vos parties sont ailleurs : ils sont gardés.
- __Désinstaller__ : supprimez le dossier d'Axiom puis, si vous ne voulez plus de vos parties, les deux dossiers ci-dessus.

Ensuite : [jouer](play.md).
