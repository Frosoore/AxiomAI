# Les magasins de mods

Un magasin est un site web qui propose des mods. Tout le monde peut en ouvrir un, sans demander la permission à personne : il
suffit de donner son adresse à Axiom.

## Trouver des mods dans un magasin

1. Menu **Mods**, puis **Gérer les mods…**, puis **Magasins de mods…**. (Dans le navigateur, c'est un onglet de la même fenêtre.)
2. Collez l'adresse du magasin, puis **Ajouter**. Axiom trouve la liste tout seul : l'adresse du site, d'un de ses dossiers ou
   d'un projet GitHub convient.
3. Ses mods s'affichent, avec un champ de recherche. Appuyez sur **Installer** : le mod est vérifié, puis allumé.

Quand un mod que vous avez reçoit une nouvelle version, le magasin affiche **Mettre à jour**. Rien n'est jamais mis à jour sans
vous. **Retirer ce magasin** oublie seulement l'adresse : les mods qui en viennent restent.

:::{warning}
Axiom ne vérifie pas ce que proposent les magasins. Un mod peut contenir un programme, qui a les mêmes droits que vous sur votre
ordinateur : n'installez que ce qui vient d'une personne de confiance.
:::

## Ouvrir son propre magasin

Un magasin est un dossier mis en ligne, avec les mods et une liste nommée `axiom-store.json` :

```text
mon-magasin/
├── axiom-store.json
├── moi.conte_du_soir-1.0.0.axmod
└── moi.grand_froid-1.0.0.axmod
```

Vous n'écrivez pas la liste vous-même :

1. Mettez vos mods dans un dossier, en fichiers `.axmod` ou tels quels, avec leurs dossiers. [Comment faire un mod](create-mods.md).
2. Ouvrez un terminal dans le dossier d'Axiom et tapez (Windows : `run.bat` au lieu de `bash run.sh`) :

   ```bash
   bash run.sh --cli mods store build /chemin/vers/mon-magasin --name "Mon magasin" --description "Des mods doux et froids."
   ```

3. Mettez __tout le dossier__ en ligne, comme vous voulez.
4. Donnez l'adresse autour de vous. Essayez-la d'abord vous-même, dans **Magasins de mods…**. Avant de publier, vous pouvez aussi
   ajouter le dossier lui-même : son chemin sur votre ordinateur fait office d'adresse.

Après chaque changement, augmentez la `version` du mod, retapez la même commande (le nom et la description sont gardés), et
remettez le dossier en ligne.

### Gratuitement, avec GitHub

Pas de site ? Un projet GitHub public suffit. Sur [github.com](https://github.com/new), créez un dépôt public, puis déposez-y le
contenu du dossier avec « Add file », « Upload files ». L'adresse de votre magasin est celle du projet :
`https://github.com/votre-nom/mon-magasin`. Un changement peut mettre cinq minutes à apparaître.

### Sur son propre site

N'importe quel hébergement qui sert des fichiers suffit, il n'y a rien à y installer. Axiom cherche `axiom-store.json` à l'adresse
donnée, puis à la racine du site. Préférez une adresse en `https://`. Le site doit laisser les programmes lire ces fichiers :
certaines protections contre les robots les bloquent.

## La liste en détail

Pour ceux qui préfèrent l'écrire avec leurs propres outils :

```json
{
  "axiom_store": 1,
  "name": "Mon magasin",
  "description": "Des mods doux et froids.",
  "mods": [
    {
      "id": "moi.grand_froid",
      "version": "1.0.0",
      "axiom_api": 1,
      "name": "Grand froid",
      "description": "Dehors, le froid vous prend votre chaleur.",
      "author": "Moi",
      "sha256": "l'empreinte du fichier, 64 caractères",
      "download_url": "moi.grand_froid-1.0.0.axmod",
      "locales": { "en": { "title": "Bitter Cold", "description": "Outside, the cold takes your warmth." } }
    }
  ]
}
```

- `id`, `version`, `sha256` et `download_url` sont nécessaires. Axiom refuse un fichier qui ne correspond pas à son empreinte.
- `download_url` part de la liste, ou c'est une adresse `https://` entière quand le fichier est ailleurs. La commande garde ces
  lignes quand elle réécrit la liste.
- `locales` est facultatif : le nom et la description dans d'autres langues.
- Plusieurs versions d'un mod peuvent rester dans la liste : Axiom propose la plus récente qui marche avec lui.
