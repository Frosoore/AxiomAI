# Mod stores

A store is a web site that offers mods. Anybody can open one, and nobody needs to ask permission: Axiom only has to be given
its address.

## Find mods in a store

1. **Mods** menu, then **Manage Mods…**, then **Mod stores…**. (In the browser, it is a tab of the same window.)
2. Paste the address of the store, then **Add**. Axiom finds the list by itself: the address of the site, of one of its folders or
   of a GitHub project will do.
3. Its mods appear, with a search field. Press **Install**: the mod is checked, then turned on.

When a mod you have gets a newer version, the store shows **Update**. Nothing is ever updated without you. **Remove this store**
only forgets the address: the mods that came from it stay.

:::{warning}
Axiom does not check what stores offer. A mod can contain a program, which has the same rights as you on your computer: only
install what comes from someone you trust.
:::

## Open your own store

A store is a folder put online, with the mods and a list named `axiom-store.json`:

```text
my-store/
├── axiom-store.json
├── me.bitter_cold-1.0.0.axmod
└── me.evening_tale-1.0.0.axmod
```

You do not write the list yourself:

1. Put your mods in a folder, as `.axmod` files or as the folders you work in. [How to make a mod](create-mods.md).
2. Open a terminal in the folder of Axiom and type (Windows: `run.bat` in place of `bash run.sh`):

   ```bash
   bash run.sh --cli mods store build /path/to/my-store --name "My store" --description "Gentle and cold mods."
   ```

3. Put __the whole folder__ online, the way you like.
4. Give the address to people. Try it yourself first, in **Mod stores…**. Before you publish, you can also add the folder itself:
   its path on your computer works as an address.

After each change, raise the `version` of the mod, type the same command again (the name and the description are kept), and put the
folder online again.

### Free, with GitHub

No site? A public GitHub project is enough. On [github.com](https://github.com/new), create a public repository, then add
the content of the folder with “Add file”, “Upload files”. The address of your store is that of the project:
`https://github.com/your-name/my-store`. A change can take five minutes to appear.

### On your own site

Any host that serves files is enough, there is nothing to install on it. Axiom looks for `axiom-store.json` at the address it was
given, then at the root of the site. Prefer an `https://` address. The site must let programs read these files: some protections
against robots block them.

## The list, in detail

For those who prefer to write it with their own tools:

```json
{
  "axiom_store": 1,
  "name": "My store",
  "description": "Gentle and cold mods.",
  "mods": [
    {
      "id": "me.bitter_cold",
      "version": "1.0.0",
      "axiom_api": 1,
      "name": "Bitter Cold",
      "description": "Outside, the cold takes your warmth.",
      "author": "Me",
      "sha256": "the fingerprint of the file, 64 characters",
      "download_url": "me.bitter_cold-1.0.0.axmod",
      "locales": { "fr": { "title": "Grand froid", "description": "Dehors, le froid vous prend votre chaleur." } }
    }
  ]
}
```

- `id`, `version`, `sha256` and `download_url` are needed. Axiom refuses a file that does not match its fingerprint.
- `download_url` is relative to the list, or a whole `https://` address when the file is somewhere else. The command keeps
  such lines when it writes the list again.
- `locales` is optional: the name and the description in other languages.
- Several versions of a mod can stay in the list: Axiom offers the newest one that works with it.
