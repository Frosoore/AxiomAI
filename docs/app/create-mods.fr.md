# Créer ses mods

Un __mod__ ajoute quelque chose au jeu, dans tous vos mondes : une façon de raconter, un personnage, une jauge, une
règle, un marché… Vous n'avez pas besoin de savoir programmer. Il y a deux chemins :

1. __[Demander à l'IA](#demander-à-lia)__ : vous décrivez, elle écrit. Quelques minutes.
2. __[Écrire de petits fichiers texte](#écrire-un-mod-soi-même)__ : vous copiez un exemple de cette page et vous changez les mots.

:::{tip}
Pour ajouter quelque chose à __un seul__ monde, inutile de créer un mod : modifiez ce monde
([Créer un monde](create-world.md)). Un mod sert à ce que vous voulez retrouver partout, ou donner à d'autres.
:::

## Demander à l'IA

1. Ouvrez le menu **Mods**, puis **Gérer les mods…**, puis **Créer un mod avec l'IA…**.
2. Décrivez ce que vous voulez, puis appuyez sur **Créer le mod**.
3. Lisez ce que l'IA propose. **Afficher les fichiers** montre tout ce qu'elle a écrit.
4. Appuyez sur **Installer**. Axiom essaie d'abord le mod dans une courte partie factice. S'il ne marche pas, rien n'est
   installé, et **Demander à l'IA de corriger** lui montre l'erreur.

### Bien demander

Dites __ce qui arrive__, __quand__, et __ce que voit le joueur__. Une seule idée à la fois : il est plus facile
d'agrandir un mod qui marche que d'en réparer un trop gros.

| Trop vague | Bien |
| --- | --- |
| « Rends le jeu plus réaliste. » | « Quand il pleut, ceux qui sont dehors perdent 1 de Chaleur par heure. Un feu la leur rend. Montre la Chaleur sur ma fiche. » |
| « Ajoute de la magie. » | « Le joueur a une jauge Mana, de 0 à 20. Un sort coûte entre 2 et 6. Dormir la remplit. À 0, aucun sort ne marche. » |
| « Un mod sur les rumeurs. » | « Tous les cinq tours, une rumeur court en ville. Garde-les, et affiche les cinq dernières dans un panneau. » |

### Le modifier

Choisissez le mod dans la liste, appuyez sur **Modifier avec l'IA…**, puis dites ce que vous voulez de différent :
« la Chaleur descend deux fois moins vite ». L'ancienne version est mise de côté. Un mod fourni avec Axiom n'est pas
touché : vous obtenez votre propre copie.

:::{warning}
Quand du texte ne suffit pas, l'IA écrit un petit programme. Un programme peut tout faire sur votre ordinateur, et Axiom
ne l'enferme pas. Lisez ce qu'on vous montre ; en cas de doute, demandez à quelqu'un qui sait lire du code, ou précisez
« sans code, seulement des fichiers texte ».
:::

## Écrire un mod soi-même

Un mod sans code est un dossier qui contient de petits fichiers texte. Un éditeur simple suffit : le Bloc-notes sous
Windows, TextEdit sous macOS (menu Format, puis « Convertir au format Texte »), ou celui que vous aimez.

### Où le mettre

Dans l'application de bureau, le menu **Mods**, puis **Gérer les mods…**, a un bouton **Ouvrir le dossier des mods**. C'est le
dossier `AxiomAI/mods` de votre dossier personnel. Créez-y un dossier par mod, puis fermez et rouvrez Axiom : le mod
apparaît dans la liste, allumé.

Vous jouez dans le navigateur ? Le dossier est le même.

### Exemple 1 : changer le ton du récit

Le plus petit mod possible : deux fichiers.

```text
moi.conte_du_soir/
├── mod.toml
└── data/
    └── prompts/
        └── ton.md
```

`moi.conte_du_soir/mod.toml` — la carte d'identité du mod :

```toml
[mod]
id = "moi.conte_du_soir"
version = "1.0.0"
axiom_api = 1
name = "Conte du soir"
description = "L'histoire est racontée comme un conte, avec douceur."
author = "Moi"
```

`moi.conte_du_soir/data/prompts/ton.md` — ce que le narrateur doit savoir, dans vos mots :

```markdown
Raconte comme un conte lu le soir à un enfant de huit ans : des phrases courtes, des images simples, une pointe d'humour.
Personne ne meurt sous les yeux du joueur ; un danger finit par une fuite, une ruse ou une rencontre.
```

C'est tout. Le nom du dossier et l'`id` sont le même mot : `votre_nom.nom_du_mod`, en minuscules, sans espace ni accent.
Gardez `axiom_api = 1` tel quel.

:::{tip}
Le narrateur relit ces consignes à chaque tour. Dix lignes claires marchent mieux que deux pages, et coûtent moins.
Dites ce qu'il doit faire plutôt que ce qu'il doit éviter.
:::

### Exemple 2 : un personnage, un lieu, un objet, un secret

```text
moi.la_serre/
├── mod.toml
└── data/
    ├── entities/iris.toml
    ├── locations/map.toml
    ├── items/graine.toml
    └── lore/secret.md
```

`moi.la_serre/mod.toml`

```toml
[mod]
id = "moi.la_serre"
version = "1.0.0"
axiom_api = 1
name = "La serre d'Iris"
description = "Une serre cachée, une jardinière qui en sait trop, et une graine qu'il ne faudrait pas planter."
author = "Moi"
```

`moi.la_serre/data/entities/iris.toml` — un fichier par personnage :

```toml
entity_id = "iris"
entity_type = "npc"
name = "Iris"
description = "Jardinière, la soixantaine, les mains tachées de vert. Elle parle à ses plantes et mal aux gens. Elle veut qu'on l'aide à retrouver sa sœur ; elle cache qu'elle sait pourquoi celle-ci est partie."

[stats]
Location = "serre"
```

`moi.la_serre/data/locations/map.toml` — les lieux et les chemins, tous dans ce fichier :

```toml
[[locations]]
location_id = "serre"
name = "La serre"
scale = "building"
description = "Du verre embué, une odeur de terre chaude, et des plantes que personne ne sait nommer."

# « start » veut dire : là où le joueur commence, quel que soit le monde.
[[connections]]
source_id = "start"
target_id = "serre"
distance_km = 1.5
```

`moi.la_serre/data/items/graine.toml` — un fichier par objet :

```toml
item_id = "graine_noire"
name = "Graine noire"
description = "Tiède, même en hiver. Plantée, elle pousse en une nuit."
category = "curiosity"
rarity = "unique"
```

`moi.la_serre/data/lore/secret.md` — ce que le narrateur ne sait que lorsqu'on en parle :

```markdown
+++
name = "La sœur d'Iris"
category = "Secret"
keywords = "sœur, soeur, sister, graine, seed"
+++
La sœur d'Iris a planté une graine noire il y a neuf ans. L'arbre au fond de la serre, c'est elle.
```

- `scale` est la taille du lieu : `world`, `country`, `zone`, `city`, `district`, `building`, `room`, ou `poi` pour un endroit précis.
- `rarity = "unique"` : le jeu n'en tiendra jamais deux.
- Une fiche `Secret` n'est donnée au narrateur que lorsqu'un de ses mots-clés apparaît dans l'histoire : il ne peut
  pas vendre la mèche avant. Les autres catégories (`Histoire`, `Légendes`…) sont à vous.

### Exemple 3 : une jauge et sa règle

```text
moi.grand_froid/
├── mod.toml
└── data/
    ├── stats/definitions.toml
    ├── rules/gel.toml
    ├── events/tempete.toml
    └── prompts/froid.md
```

`moi.grand_froid/mod.toml`

```toml
[mod]
id = "moi.grand_froid"
version = "1.0.0"
axiom_api = 1
name = "Grand froid"
description = "Dehors, le froid vous prend votre chaleur. Un feu ou un abri vous la rend."
author = "Moi"
```

`moi.grand_froid/data/stats/definitions.toml` — toutes les jauges dans ce fichier :

```toml
[[definitions]]
stat_id = "Chaleur"
name = "Chaleur"
description = "Baisse dehors dans le froid, remonte près d'un feu, au chaud ou avec un vêtement sec."
value_type = "numeric"
applies_to = ["player"]
temporary = false
parameters = { min = 0, max = 100, start = 100 }
```

`moi.grand_froid/data/rules/gel.toml` — une règle par fichier :

```toml
rule_id = "gel"
target_entity = "player"

[conditions]
stat = "Chaleur"
comparator = "<="
value = 0

[[actions]]
type = "stat_change"
stat = "Health"
delta = -10
```

`moi.grand_froid/data/events/tempete.toml` — ce qui arrive à une date donnée :

```toml
event_id = "tempete"
trigger_minute = 2880
title = "La tempête"
description = "Au bout de deux jours, une tempête de neige coupe les routes jusqu'au lendemain."
```

`moi.grand_froid/data/prompts/froid.md`

```markdown
C'est l'hiver le plus dur depuis cent ans. À chaque réponse où le joueur est dehors, fais baisser sa Chaleur de 5 à 15
selon le temps passé et ses vêtements ; près d'un feu ou à l'abri, fais-la remonter de 20. Montre le froid par des
détails (doigts raides, souffle blanc) plutôt que par des chiffres.
```

- La jauge apparaît sur la fiche du joueur. C'est le narrateur qui la fait bouger, d'où la consigne : sans elle, il l'oublierait.
- La règle, elle, ne dépend pas du narrateur. Tant que la Chaleur est à 0, la santé baisse de 10 à chaque tour.
- Une règle compare avec `<=`, `>=`, `<`, `>`, `==` ou `!=`. Elle peut ajouter ou retirer (`stat_change` et `delta`) ou
  fixer une valeur (`stat_set` et `value`).
- Un nom de stat s'écrit exactement comme dans le monde. Dans les mondes fournis avec Axiom, la santé s'appelle
  `Health` dans les fichiers, même si l'écran affiche « Santé ». Une règle sur une stat que le monde n'a pas ne fait rien.
- `trigger_minute` se compte en minutes de l'histoire depuis le début : 1440 par jour.

### Tout ce qu'un mod sans code peut contenir

| Fichier | Ce qu'il apporte |
| --- | --- |
| `data/prompts/*.md` | Des consignes pour le narrateur |
| `data/entities/*.toml` | Des personnages, des groupes, des créatures |
| `data/locations/map.toml` | Des lieux et des chemins |
| `data/items/*.toml` | Des objets |
| `data/stats/definitions.toml` | Des jauges et d'autres choses à compter |
| `data/rules/*.toml` | Ce qui se passe quand une jauge atteint une valeur |
| `data/events/*.toml` | Ce qui arrive à une date donnée |
| `data/lore/*.md` | Des connaissances et des secrets |

Ces fichiers sont les mêmes que ceux d'un monde ; chaque clé est décrite dans
[le format des mondes](https://frosoore.github.io/AxiomAI/fr/guides/universe-format.html). Le monde passe toujours en premier : s'il a déjà un personnage `iris`, le
vôtre est ignoré. Un mod ne peut pas apporter le personnage du joueur.

Deux mods de ce genre sont fournis avec Axiom, éteints : **Le chien à trois pattes** et **Narrateur film noir**.

### Essayer, puis corriger

1. Fermez et rouvrez Axiom. Si votre `mod.toml` contient une faute, un message en haut de la liste le dit. Si rien n'apparaît, le fichier est mal placé.
2. Un fichier que le jeu ne comprend pas empêche le mod de démarrer, et sa fiche dit lequel et pourquoi (par exemple : un
   guillemet oublié, ou `descripton` au lieu de `description`).
3. Commencez une partie. **Annuler le tour** permet de rejouer la même scène après un changement.
4. Vous avez modifié un fichier ? Éteignez puis rallumez le mod : il est relu. S'il n'avait pas pu démarrer, rouvrez Axiom.

Éteindre un mod retire ce qu'il a apporté ; ses jauges et ses personnages reviennent tels quels si vous le rallumez.

:::{tip}
Pour une vérification complète, avec une courte partie factice, tapez dans le dossier d'Axiom :
`bash run.sh --cli mod test` suivi du chemin de votre mod (sous Windows : `run.bat --cli mod test`).
La même commande avec `mod new moi.essai --type content` crée un mod d'exemple qui contient un fichier de chaque sorte.
:::

## Le donner aux autres

Un mod se donne sous forme d'un seul fichier, qui finit par `.axmod`. C'est un simple fichier zip renommé.

1. Compressez __le dossier du mod__ :
   - Windows : clic droit sur le dossier, « Compresser dans », « Fichier ZIP » (ou « Envoyer vers », « Dossier compressé ») ;
   - macOS : clic droit, « Compresser » ;
   - Linux : clic droit, « Compresser », au format zip.
2. Renommez le fichier : `moi.grand_froid.zip` devient `moi.grand_froid.axmod`. Sous Windows, si vous ne voyez pas `.zip`,
   cochez d'abord « Extensions de noms de fichiers » dans le menu Affichage de l'explorateur.
3. Envoyez-le. L'autre personne ouvre **Gérer les mods…**, puis **Installer depuis un fichier…**.

Avant de le partager :

- jouez cinq tours avec, dans deux mondes différents ;
- augmentez `version` à chaque changement (`1.0.1`, `1.1.0`…) ;
- n'y mettez que des textes que vous avez écrits ou que vous avez le droit de partager.

Pour le moment, les mods se partagent sous la même licence libre qu'Axiom
([AGPL](https://www.gnu.org/licenses/agpl-3.0.html)) : tout le monde peut les utiliser, les modifier et les redonner. Vous pouvez
aussi [ouvrir votre magasin de mods](stores.md), ou les échanger sur [Discord](https://discord.gg/ttyjqvX3tp).

### Le traduire (facultatif)

Le narrateur parle déjà la langue du joueur. Pour que le nom et la description du mod se traduisent aussi, ajoutez un
fichier par langue, `locales/en.json`, `locales/es.json`… :

```json
{
  "title": "Bitter Cold",
  "description": "Outside, the cold takes your warmth. A fire or a shelter gives it back."
}
```

## Aller plus loin

Des dés, des boutons, un panneau, des prix qui bougent tout seuls : cela demande du code Python. Le plus simple est de
demander à l'IA, puis de lire ce qu'elle a fait. Trois mods fournis avec Axiom servent de modèles : **Survie**, **Marché** et
**Duels aux dés**. Pour écrire le vôtre, suivez le [guide du développeur de mods](https://frosoore.github.io/AxiomAI/fr/guides/mods.html).
