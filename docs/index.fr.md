# Axiom AI

Vous dites ce que fait votre personnage. Une IA raconte ce qui arrive. Pendant ce temps, Axiom tient les comptes, santé,
argent, objets, heure, lieux, pour que le monde reste le même du premier au centième tour.

Il tourne sur votre ordinateur, c'est un logiciel libre, et c'est une **toute première version** (alpha) : il marche, et
il change encore beaucoup.

## Je veux…

| | |
| --- | --- |
| **Installer Axiom** | [Installer et connecter une IA](manual/install.md) |
| **Jouer** | [Jouer](manual/play.md) : agir, corriger l'IA, revenir en arrière |
| **Créer un monde** | [Créer un monde](manual/create-world.md) : de cinq réponses à un roman |
| **Changer le jeu** | [Créer ses mods](manual/create-mods.md) : avec l'IA, ou en copiant un exemple. Sans programmer |
| **Le régler** | [Les paramètres et les mods](manual/settings.md) |
| **Résoudre un problème** | [Quand ça ne va pas](manual/troubleshooting.md) |
| **Programmer avec** | [Démarrage rapide de la bibliothèque Python](quickstart.md) |

L'application contient aussi sept courts tutoriels : menu **Aide**, puis **Tutoriels**.

```{toctree}
:hidden:
:maxdepth: 1
:caption: Manuel

manual/install
manual/play
manual/create-world
manual/create-mods
manual/settings
manual/troubleshooting
```

```{toctree}
:hidden:
:maxdepth: 1
:caption: Approfondir

guides/universe-format
guides/saves
guides/memory
guides/images
guides/populate
```

```{toctree}
:hidden:
:maxdepth: 1
:caption: Pour les développeurs

quickstart
guides/mods
guides/cli
guides/backends
api/index
```

## La bibliothèque

Le moteur est aussi une bibliothèque Python sans aucune fenêtre, `axiomai-engine` : l'application, la page web et le
terminal s'en servent tous. Voyez le [démarrage rapide](quickstart.md) et la [référence](api/index.md).

## Liens

- [Code source](https://github.com/Frosoore/AxiomAI)
- [Discord](https://discord.gg/ttyjqvX3tp)
- [Signaler un problème](https://github.com/Frosoore/AxiomAI/issues)

Axiom AI est distribué sous licence [GNU AGPL v3 ou plus récente](https://www.gnu.org/licenses/agpl-3.0.html). Qui le
redistribue garde le fichier `NOTICE` et sa mention : « Based on Axiom AI by Pinpanicaille and Frosoore ».
