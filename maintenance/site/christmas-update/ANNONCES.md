# Christmas Update : sortie de la 1.0 bêta

## L'ordre des étapes

1. **Jouer une heure** avec une copie de sa propre sauvegarde. (L'essai sur Windows, TICKET-069, est reporté après la sortie.)
2. **Relire** les quatre articles (`landing/content/blog/2026-12-25-*.md`), signés Pinpanicaille. Si la sortie est décalée, changer
   `date` en haut de chacun, puis `python landing/build_site.py`.
3. **Fusionner** la demande de fusion n° 10 dans `main`. Le site, le blog et les deux documentations se publient tout seuls ;
   attendre que l'action « docs » soit verte et ouvrir le site.
4. **Publier le moteur sur PyPI**, avant l'annonce : les articles donnent la commande d'installation. Sur son ordinateur, à jour
   de `main` :

   ```bash
   .venv/bin/python -m pip install build twine
   ```
   ```bash
   ./publish_engine.sh current --dry
   ```
   ```bash
   ./publish_engine.sh current
   ```

   Le jeton PyPI se tape au moment de l'envoi (nom : `__token__`). Une version publiée ne peut jamais être remplacée, seulement
   suivie d'une autre (`./publish_engine.sh beta` donne 1.0.0b2). Répétition possible : `current --test` (TestPyPI).
5. **Créer la version sur GitHub** : étiquette `v1.0.0b1`, cocher « pre-release », texte ci-dessous, joindre `assets/axiom.gif`.
   Il existe un vieux brouillon « Release v1.0.0: AIRPG » : ne pas le publier par erreur.
6. **Annoncer**, un endroit à la fois : Discord d'abord, le reste un ou deux jours plus tard, une fois les premiers bugs corrigés.
   Relire les règles de chaque communauté sur l'autopromotion.

Après les fêtes : retirer le chapeau du logo (groupe `christmas-hat` des deux `icon.svg`).

---

## GitHub (version)

**Titre :** Axiom 1.0 beta: the Christmas Update

> The biggest update Axiom has ever had.
>
> - **Nearly everything is a mod.** Inventory, time, memory, interfaces: switch them off, replace them, write yours with or without code, or ask the AI for one.
> - **Mod stores for everybody.** Any web site or GitHub project can be one. Paste its address, browse, install.
> - **The AI keeps better accounts.** You see what each turn counted, and undo a line in one click.
> - **Characters remember.** They have an opinion of you, and act on it while you are looking elsewhere.
> - **Four worlds**, a map, risky actions that can fail, ten languages, seven tutorials and a manual in English and French.
> - Both interfaces, desktop and browser, were redone.
>
> **It is a beta.** It is complete, but few people have tried it. We especially need reports from Windows and from small local AIs. Your existing games should open; copy your `AxiomAI` folder first anyway.
>
> Install: https://frosoore.github.io/AxiomAI/app/en/install.html
> Everything that changed: https://frosoore.github.io/AxiomAI/dev-updates.html
> Python engine: `pip install "axiomai-engine>=1.0.0b1"`

---

## Discord

**English**

> 🎄 **Axiom 1.0 beta is out: the Christmas Update!**
>
> Biggest update ever, by far:
> • nearly everything is a mod now, and you can make one without writing any code (or ask the AI to do it)
> • anybody can open a mod store, a GitHub project is enough
> • characters remember what you did to them, and act behind your back
> • you see what every turn counted, and fix it in one click
> • four worlds to play, from a cosy repair shop to a leaking space station
>
> It's a beta, so please break it and tell us how. Windows players and people with a local AI, we need you the most.
> The story: <https://frosoore.github.io/AxiomAI/blog/the-christmas-update.html>
> Install: <https://frosoore.github.io/AxiomAI/app/en/install.html>

**Français**

> 🎄 **Axiom 1.0 bêta est là : la Christmas Update !**
>
> La plus grosse mise à jour de l'histoire d'Axiom, et de loin :
> • presque tout est un mod, et on peut en créer sans écrire une ligne de code (ou le demander à l'IA)
> • tout le monde peut ouvrir son magasin de mods, un projet GitHub suffit
> • les personnages se souviennent de ce que vous leur avez fait, et agissent dans votre dos
> • chaque tour montre ce qu'il a compté, et se corrige d'un clic
> • quatre mondes prêts à jouer, de l'atelier douillet à la station spatiale qui fuit
>
> C'est une bêta : cassez-la et racontez-nous comment. Les joueurs sous Windows ou avec une IA locale, c'est vous qu'on attend le plus.
> L'histoire (en anglais) : <https://frosoore.github.io/AxiomAI/blog/the-christmas-update.html>
> Installer : <https://frosoore.github.io/AxiomAI/app/fr/install.html>

---

## Reddit, communauté SillyTavern

**Titre :** I got tired of my AI game master forgetting my wounds, so we built an open source RPG that keeps the accounts (imports your character cards)

> Axiom is a free, open source role-playing game where the AI tells the story and a separate engine keeps track of everything: health, money, objects, time, places, what people think of you. If the AI says you spent money you don't have, the engine says no.
>
> We just released the 1.0 beta. Things that may interest you here:
>
> - your SillyTavern character cards can be imported and become a playable world;
> - you can go back to any turn, with everything exactly as it was, or branch from there;
> - long memory: summary, notes on people and facts, search through the whole story;
> - nearly everything is a mod, including text-only ones, and you can host your own mod store;
> - it works with Ollama, LM Studio or any OpenAI-compatible service. No account, no telemetry.
>
> What it does badly: small local models struggle with our biggest world, and the AI still forgets to report a change now and then (you can see it and fix it in one click). We have not tried it on Windows since the rewrite, so I am looking for brave people.
>
> I'm one of the authors. Honest feedback welcome, especially the unpleasant kind.
> https://github.com/Frosoore/AxiomAI

---

## Reddit, communauté des IA locales

**Titre :** What we learned playing 40-turn RPG games with real LLMs: they forget to report state changes one turn out of two

> We make an open source RPG engine (AGPL) where the model narrates freely, then declares the state changes in a structured block that the engine checks. With a fake model, all our tests passed. With real ones, from about the ninth turn, the block was missing one turn out of two.
>
> What helped: showing the model its own past blocks in the history, asking again for the block alone when it is missing, and a second pass that reads the story and checks the accounts. Down to about one out of ten. On 24 questions about a 200-turn game, long memory went from 9 right and 10 wrong to 20 right and 0 wrong.
>
> What is still bad: our biggest world does not fit in 8k of context, and retrieving an old memory with none of its original words mostly fails.
>
> Write-up: https://frosoore.github.io/AxiomAI/blog/forty-turns-with-a-real-ai.html
> Code: https://github.com/Frosoore/AxiomAI
>
> I'm one of the authors. If you try it with Ollama, LM Studio or KoboldCpp, tell me which model held up.

---

## LinuxFr et sites francophones

**Titre :** Axiom AI 1.0 bêta, un jeu de rôle libre raconté par une IA

> Axiom AI est un jeu de rôle sous licence AGPL. Vous écrivez ce que fait votre personnage, une IA raconte ce qui arrive, et un moteur séparé tient les comptes : santé, argent, objets, heure, lieux, opinion des personnages. L'IA a de l'imagination, le moteur a de la mémoire.
>
> Il tourne sur votre ordinateur, avec une IA locale (Ollama, LM Studio) ou un service en ligne, dans une fenêtre, un navigateur ou un terminal. Pas de compte, pas de télémétrie.
>
> Cette version refait presque tout. Chaque fonction est devenue un mod que l'on peut éteindre, remplacer ou écrire, y compris sans programmer. Chacun peut héberger son propre magasin de mods : un dossier sur un site suffit. On peut revenir à n'importe quel tour, et voir puis corriger ce que chaque tour a compté. Quatre mondes sont fournis, et l'interface existe en dix langues.
>
> C'est une bêta : elle est complète, mais peu de gens l'ont essayée. Les grands mondes restent lourds pour une petite IA locale. Les retours sont les bienvenus.
>
> Documentation en français : https://frosoore.github.io/AxiomAI/app/fr/
> Code source : https://github.com/Frosoore/AxiomAI
