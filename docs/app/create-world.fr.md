# Créer un monde

Un monde dit à l'IA où l'on est, qui y vit et ce qui se compte. Il peut tenir en cinq réponses, ou être un roman. Ce que
vous laissez vide, l'IA l'invente pendant la partie.

## Commencer petit

**Créer un monde** pose cinq courtes questions : un nom, le monde, où il commence, quelqu'un à rencontrer, ce qui se
compte. Seul le nom est obligatoire, et on peut y jouer tout de suite.

Jouez-y dix tours avant d'ajouter quoi que ce soit. Vous verrez vite ce qui manque, et ce qu'il était inutile d'écrire.

Vous avez une fiche de personnage SillyTavern ? **Importer une fiche de personnage** en fait un monde.

## L'atelier

**Modifier ce monde**, dans le menu de sa carte, ouvre l'atelier. Une page par sujet :

| Page | À quoi elle sert |
| --- | --- |
| L'essentiel | Le texte que l'IA relit à chaque tour, le premier texte de l'histoire, le ton |
| Personnages | Les gens, les groupes, les créatures |
| Lieux et carte | Les lieux et les chemins qui les relient |
| Objets | Les objets particuliers ; les autres apparaissent d'eux-mêmes dans l'histoire |
| Savoir | Des fiches que l'IA ne lit que lorsque la scène en parle |
| Stats | Ce qui se compte : santé, argent, réputation… |
| Règles | Ce qui arrive tout seul quand une stat atteint une valeur |
| Événements | Ce qui arrive à une date donnée |
| Questions | Ce qu'on demande au joueur avant de commencer |
| Écrire avec l'IA | L'IA propose ; vous lisez avant d'ajouter |
| Fichiers | Le même monde, sous forme de fichiers texte |

Rien n'est écrit tant que vous n'enregistrez pas. **Vérifier mon monde** liste ce qui est inachevé ou contradictoire.

## Ce qui fait un bon monde

### Le texte du monde : court et concret

L'IA le relit à chaque tour. Quelques phrases précises valent mieux que dix pages :

- Faible : « Une ville sombre et mystérieuse, pleine de dangers et de secrets. »
- Fort : « Highport vit de ses grues. La Guilde possède les quais, le Conseil possède la police, et qui se fait prendre
  avec un cristal y perd une main. »

La version forte donne à l'IA des gens, une loi et une menace dont se servir.

### Le premier texte : finir sur quelque chose à répondre

Le joueur doit savoir où il est, qui est là, et avoir envie de réagir. Finissez sur une question, un bruit, une main
tendue ; pas sur un paysage.

### Les personnages : ce qu'ils veulent, ce qu'ils cachent

Deux ou trois lignes suffisent : une manière d'être, une envie, un secret, un lieu. Trois personnes qui veulent des choses
incompatibles font une meilleure histoire que vingt noms.

### Les secrets : dans une fiche, pas dans le texte du monde

Une IA qui connaît la fin de l'histoire a tendance à la raconter. Écrivez chaque secret dans une fiche **Savoir** de catégorie
`Secret`, avec des mots-clés : l'IA ne la reçoit que lorsqu'un de ces mots apparaît dans l'histoire.

### Les stats et les règles : peu

Une stat que rien ne change ne sert à rien. Quatre ou cinq suffisent largement. Pour chacune, demandez-vous : qu'est-ce qui
la fait baisser ? que se passe-t-il tout en bas ? La seconde réponse est une règle : « quand la Santé est à 0, le
personnage meurt ». L'IA ne peut pas aller contre une règle.

### Les questions : une à trois

« D'où venez-vous ? », « Que fuyez-vous ? ». Les réponses vont dans le premier texte et dans la mémoire de l'IA.

## Se faire aider par l'IA

Dans la page **Écrire avec l'IA**, cochez ce que vous voulez, ajoutez une idée si vous en avez une, et appuyez sur **Me montrer
d'abord**. L'IA s'appuie sur le texte du monde : écrivez-le avant de demander le reste.

## Partager un monde

**Enregistrer dans un fichier (.axiom)**, dans le menu de la carte, fait un seul fichier. Celui qui le reçoit l'ouvre avec
**Importer .axiom**. Vos parties n'y sont pas.

L'IA répond d'elle-même dans la langue du joueur. Les textes que vous avez écrits peuvent aussi être traduits : voyez
[le format des mondes](https://frosoore.github.io/AxiomAI/fr/guides/universe-format.html), qui décrit aussi chaque fichier pour ceux qui préfèrent écrire à la main.

Ensuite : [créer ses mods](create-mods.md).
