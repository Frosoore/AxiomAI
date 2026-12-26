# Axiom AI

[![Website](https://img.shields.io/badge/site-axiom%20ai-89b4fa.svg)](https://frosoore.github.io/AxiomAI/)
[![Documentation](https://img.shields.io/badge/docs-en%20ligne-blue.svg)](https://frosoore.github.io/AxiomAI/app/fr/)
[![Python 3.11+](https://img.shields.io/badge/python-3.11+-blue.svg)](https://www.python.org/downloads/)
[![Discord](https://img.shields.io/badge/discord-join-5865F2.svg)](https://discord.gg/ttyjqvX3tp)
[![Licence : AGPL v3](https://img.shields.io/badge/Licence-AGPL_v3-blue.svg)](LICENSE)

[English](README.md) · **Français**

**Un jeu de rôle raconté par une IA, dans un monde qui n'oublie pas.** Vous dites ce que fait votre personnage ; l'IA raconte
ce qui arrive ; Axiom tient les comptes : santé, argent, objets, heure, lieux, et ce que les gens pensent de vous.

**Nouveau : [la Christmas Update, Axiom 1.0 bêta](https://frosoore.github.io/AxiomAI/blog/the-christmas-update.html)** (en anglais).

![Axiom en 25 secondes : un tour raconté et compté, un retour en arrière, des mods qu'on allume](assets/axiom.gif)

![Une partie en cours : le récit, la fiche du personnage, les gens présents, la carte](assets/in_game.png)

Il tourne sur votre ordinateur, avec l'IA de votre choix : une IA installée chez vous (gratuite, et rien n'en sort) ou un service en
ligne. Pas de compte, pas de télémétrie. C'est la **1.0 bêta** : elle est complète et elle marche, mais peu de gens l'ont encore essayée.

## Commencer

Il faut [Python](https://www.python.org/downloads/) 3.11, 3.12, 3.13 ou 3.14, pas encore 3.15 (sous Linux, aussi `python3-venv` et `libxcb-cursor0`).

```bash
git clone https://github.com/Frosoore/AxiomAI.git
cd AxiomAI
bash run.sh          # Windows : run.bat
```

Le premier démarrage installe ce qu'il faut : plusieurs minutes, environ 1 Go. Connectez ensuite une IA dans les paramètres ;
[le manuel](docs/app/install.fr.md) l'explique pas à pas. Le menu **Aide** contient sept courts tutoriels.

| | |
| --- | --- |
| `bash run.sh` | dans une fenêtre |
| `bash run.sh --web` | dans votre navigateur |
| `bash run.sh --cli` | dans le terminal ; un monde par son dossier : `bash run.sh --cli play universes/Myria/` |

Quatre mondes sont prêts à jouer : *Myria* (vapeur, poudre et magie interdite), *Eleven Minutes in the Dark* (une enquête à huis
clos), *Kettle Station* (survie dans l'espace) et *Small Repairs* (un conte doux et drôle).

## Documentation

Sur le web : [l'application](https://frosoore.github.io/AxiomAI/app/fr/) et [le moteur](https://frosoore.github.io/AxiomAI/fr/).

| Je veux… | |
| --- | --- |
| Installer, connecter une IA | [Installer](docs/app/install.fr.md) |
| Jouer | [Jouer](docs/app/play.fr.md) |
| Créer un monde | [Créer un monde](docs/app/create-world.fr.md) |
| Créer un mod sans programmer | [Créer ses mods](docs/app/create-mods.fr.md) |
| Trouver des mods, ouvrir un magasin | [Les magasins de mods](docs/app/stores.fr.md) |
| Le régler | [Les paramètres et les mods](docs/app/settings.fr.md) |
| Résoudre un problème | [Quand ça ne va pas](docs/app/troubleshooting.fr.md) |
| Programmer un mod | [Guide du développeur de mods](docs/guides/mods.fr.md) |
| Utiliser la bibliothèque Python | [Démarrage rapide](https://frosoore.github.io/AxiomAI/fr/quickstart.html) |

## Ce qu'il fait

- **Il se souvient.** Un résumé, des notes sur les gens et les faits, et une recherche dans toute l'histoire, pour que le tour 200
  soit d'accord avec le tour 3.
- **Il compte.** Santé, argent, objets et heure changent avec l'histoire et suivent les règles du monde. Ce qu'un tour a compté se
  voit, et se corrige.
- **Il revient en arrière.** À n'importe quel tour, exactement comme c'était ; ou dans une copie, pour essayer un autre chemin.
- **Le monde vit sans vous.** Les personnages ont un lieu, un avis sur vous, et agissent pendant votre absence.
- **Vous créez les mondes.** Cinq questions suffisent pour commencer ; l'atelier va aussi loin que vous voulez. Un monde est un dossier
  de fichiers texte, qui se partage en un seul fichier `.axiom`.
- **Vous changez le jeu.** Presque chaque fonction est un mod qui peut s'éteindre. Ajoutez les vôtres : demandez-en un à l'IA, copiez un
  exemple fait de fichiers texte, ou écrivez du Python.
- **Dix langues**, et l'import des cartes de personnage SillyTavern.

| Vos mondes | L'atelier |
| --- | --- |
| ![Vos mondes](assets/main_menu.png) | ![L'atelier](assets/creator.png) |

## Pour les développeurs

Le moteur (`axiom/`) est une bibliothèque Python sans aucune fenêtre ; l'application, la page web, le terminal et vos scripts s'en
servent tous. Son petit noyau (`axiom/kernel/`) charge des **mods** (`mods/`) : même le tour, la mémoire et les interfaces en sont.

```python
from axiom.config import load_config, build_llm_from_config
from axiom.db_helpers import create_new_save
import axiom

save_id = create_new_save("MyWorld.db", "Alice", "Normal")
session = axiom.Session("MyWorld.db", save_id, llm=build_llm_from_config(load_config()))
print(session.take_turn("J'ouvre la porte de la taverne.").narrative_text)
```

- [Architecture](ARCHITECTURE.md) (en anglais) : où va le code, et pourquoi.
- [Les commandes](https://frosoore.github.io/AxiomAI/fr/guides/cli.html) et [les mods](docs/guides/mods.fr.md), dont le mode de secours : `axiom --safe-mode play`.
- Tests : `bash test.sh`. Diagnostic : `.venv/bin/python -m tools.diagnostic`.

Corrections, mods, traductions et mondes sont les bienvenus : ouvrez une pull request, ou parlez-en sur
[Discord](https://discord.gg/ttyjqvX3tp) ou dans les [issues](https://github.com/Frosoore/AxiomAI/issues).

## Licence

[GNU AGPL v3 ou plus récente](LICENSE). Qui redistribue Axiom garde le fichier `NOTICE` et sa mention : *« Based on Axiom AI
(https://github.com/Frosoore/AxiomAI) by Pinpanicaille and Frosoore. »* Pour le moment, les mods sont distribués sous la même licence.
