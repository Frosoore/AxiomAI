# Axiom Engine

**Axiom Engine** (`axiomai-engine`, importé sous le nom `axiom`) est la bibliothèque Python derrière Axiom AI : un moteur de jeu
narratif sans aucune fenêtre. L'IA raconte, le moteur tient les comptes. Il se pilote depuis un script, un robot, un serveur ou un
terminal.

:::{tip}
Vous voulez jouer, créer un monde ou faire un mod sans programmer ? C'est l'autre documentation :
[Axiom AI, l'application](https://frosoore.github.io/AxiomAI/app/fr/).
:::

```python
import axiom
from axiom.config import load_config, build_llm_from_config
from axiom.db_helpers import create_new_save

llm = build_llm_from_config(load_config())
save_id = create_new_save("MyWorld.db", "Alice", "Normal")

session = axiom.Session("MyWorld.db", save_id, llm=llm)
result = session.take_turn("I open the tavern door.")
print(result.narrative_text)
```

## Par où commencer

| Je veux… | |
| --- | --- |
| **Jouer un premier tour depuis Python** | [Démarrage rapide](quickstart.md) |
| **Le faire depuis le terminal** | [Les commandes](guides/cli.md) |
| **Connecter une IA** | [Les fournisseurs d'IA](guides/backends.md) |
| **Écrire un monde en fichiers texte** | [Le format des mondes](guides/universe-format.md) |
| **Remplir un monde avec une IA** | [Populate](guides/populate.md) |
| **Programmer un mod** | [Le guide des mods](guides/mods.md) |
| **Comprendre les sauvegardes et le retour en arrière** | [Les sauvegardes](guides/saves.md) |
| **Comprendre la mémoire** | [La mémoire](guides/memory.md) |
| **Chercher une fonction** | [La référence](api/index.md) |

```{toctree}
:hidden:
:maxdepth: 1
:caption: Commencer

quickstart
guides/cli
guides/backends
```

```{toctree}
:hidden:
:maxdepth: 1
:caption: Créer

guides/universe-format
guides/populate
guides/mods
```

```{toctree}
:hidden:
:maxdepth: 1
:caption: Comment ça marche

guides/saves
guides/memory
guides/images
```

```{toctree}
:hidden:
:maxdepth: 2
:caption: Référence

api/index
```

## Liens

- [Code source](https://github.com/Frosoore/AxiomAI)
- [Discord](https://discord.gg/ttyjqvX3tp)
- [Signaler un problème](https://github.com/Frosoore/AxiomAI/issues)

Axiom AI est distribué sous licence [GNU AGPL v3 ou plus récente](https://www.gnu.org/licenses/agpl-3.0.html). Qui le
redistribue garde le fichier `NOTICE` et sa mention : « Based on Axiom AI by Pinpanicaille and Frosoore ».
