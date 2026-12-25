# Le système de mods (`.axmod`)

*[Read this guide in English](mods.md)*

Pour faire un mod __sans programmer__, voyez plutôt [Créer ses mods](https://frosoore.github.io/AxiomAI/app/fr/create-mods.html).

Axiom AI repose sur une architecture de **micro-noyau extensible** : la majorité des mécaniques de jeu, de l'orchestration narrative, de la mémoire cognitive, des fournisseurs d'IA, de l'aide intégrée, de l'import SillyTavern et des interfaces utilisateur vivent dans des **mods** modulaires (dossiers ou archives ZIP `.axmod`), tandis que le noyau (`axiom/`) fournit le micro-noyau, la persistance SQLite, l'event sourcing, les tours transactionnels et le format des univers.

Ce guide présente l'architecture, les **19 mods officiels + 5 exemples fournis** (`community.*`), le flux de création pour les moddeurs, les commandes CLI et les limites actuelles.

---

## 1. Vision et Principes Fondamentaux

Le système de mods repose sur trois principes directeurs :

1. **Modularité :** Les sous-systèmes de jeu (pipeline de tour, règles du monde, temps, inventaire, RAG, mémoire vivante, illustrations, fournisseurs LLM, interfaces, aide, import SillyTavern) sont découpés en mods activables/désactivables dans `mods/`. Le tour de jeu lui-même est un mod (`axiom.turn`).
2. **Création assistée ou manuelle :** L'échafaudage (`scaffold`), la validation statique/unitaire (`tester`), le rechargement à chaud (`dev`) et la génération par LLM (mod `axiom.mod_creator`) préparent les mods dans un dossier de travail et affichent un diff lisible avant installation. **Attention :** les mods s'exécutent dans le processus Python principal sans **aucun bac à sable (sandbox) système ou Python** ; relisez toujours le diff et le code d'un mod tiers ou généré avant de l'activer.
3. **Réversibilité :** Tout enregistrement passe par `ModContext`. Les hooks, slots, services et tâches de fond standard s'activent et se désactivent à chaud ; les mods utilisant des patches ou du code brut déclaré attendent le prochain lancement.

---

## 2. Cartographie du Système Modulaire

```
                     ┌──────────────────────────────────────────────┐
                     │          Store / Index JSON (opt-in)         │
                     │      (axiom mods search / install --repo)     │
                     └──────────────────────┬───────────────────────┘
                                            │ Hash SHA-256
                                            ▼
┌──────────────────────────────────────────────────────────────────────────────────┐
│                             ÉCOSYSTÈME DE MODS (.axmod)                          │
├──────────────────────┬─────────────────────────────┬─────────────────────────────┤
│    MONDE & TOUR      │      MÉCANIQUES DE JEU      │          MÉMOIRE            │
│     axiom.world      │      axiom.time             │    axiom.rag (ChromaDB)     │
│     axiom.turn       │      axiom.inventory        │ axiom.living_memory (Faits) │
│   axiom.minimal_chat │      core.stat_dynamics     │                             │
├──────────────────────┼─────────────────────────────┼─────────────────────────────┤
│  FOURNISSEURS & ART  │         INTERFACES          │      OUTILS & EXEMPLE       │
│   axiom.providers    │        axiom.ui.web         │      axiom.help_system      │
│ axiom.illustrations  │        axiom.ui.qt          │      axiom.sillytavern      │
│                      │        axiom.cli            │ community.survival (off)    │
└───────────┬──────────┴──────────────┬──────────────┴──────────────┬──────────────┘
            │ Hooks                   │ Slots (Collect, Chain, Excl)│ Patches (@patchable)
            ▼                         ▼                             ▼
┌──────────────────────────────────────────────────────────────────────────────────┐
│                                 MICRO-NOYAU                                      │
├──────────────────────────────────────────────────────────────────────────────────┤
│ • Chargeur & Résolveur DAG (Topologie, Conflits, Ordre utilisateur)              │
│ • Registre Central (Hooks, Slots typés, Services inter-mods)                     │
│ • Bus d'Exécution & Gel de Pas (step_patch_freeze, KernelStepContext)            │
│ • Persistance Transactionnelle (TurnWriteBatch, Époques de Session)              │
│ • Registre de Sauvegarde Déclaratif (EVENTS, STEP_KEYED, VERSIONED_KV, CUSTOM)   │
│ • CLI & Mode Sans Échec (axiom --safe-mode ...)                                  │
└──────────────────────────────────────────────────────────────────────────────────┘
```

---

## 3. Répertoire des 19 Mods Officiels (+ 5 Exemples Fournis)

| Mod ID | Rôle & Responsabilité | Points d'ancrage clés | Politique de Persistance |
| --- | --- | --- | --- |
| **`axiom.world`** | Entités, statistiques de base, évaluation RulesEngine et graphe de lieux. | Hooks `gather_context`, `arbitrate_mutations` ; Slot `entity_types`. | `events` (`Event_Log` / `State_Cache`) |
| **`axiom.turn`** | Pipeline narratif complet, boucle de correction, canonisation et routage des tool-calls. | Hooks `execute_step`, `regenerate_step` ; Slots `prompt_sections`, `output_fields`, `stream_filter`, `final_text_filter`, `llm_backend`. | `events` (`Event_Log`) |
| **`axiom.minimal_chat`** | Pipeline de secours chat léger (**désactivé par défaut**, promu automatiquement si `axiom.turn` est coupé ou en erreur). | Hooks `axiom.kernel:execute_step`, `axiom.kernel:regenerate_step`. | Aucune |
| **`axiom.companion`** | Mode Compagnon : un héros joué par l'IA décide de son action à chaque tour. | Hook `axiom.kernel:collect_intents`. | Aucune |
| **`axiom.mod_creator`** | Écrit un mod avec l'IA à partir d'une demande, puis l'installe après confirmation (gestionnaire de mods du bureau et du web, `axiom mods generate`). | Service `mod_creator`. | Aucune |
| **`core.stat_dynamics`** | Modificateurs temporaires de stats, décroissance temporelle et dynamique repos/fatigue. | Hooks `gather_context`, `arbitrate_stats`, `after_step`. | `step_keyed_table` (`Modifier_Snapshots`) |
| **`axiom.time`** | Horloge diégétique, Timekeeper, Timeline, événements programmés et Chronicler hors-champ. | Hook `after_step` ; Service `time` ; Slot `output_fields` (`elapsed_minutes`). | `step_keyed_table` (`Timeline`, `Fired_Scheduled_Events`) |
| **`axiom.inventory`** | Arborescence d'objets et conteneurs imbriqués (profondeur max 5). | Service `inventory` ; Slot `output_fields` (`inventory_changes`). | `step_keyed_table` (`Inventory_Snapshots`) |
| **`axiom.rag`** | Mémoire vectorielle locale via ChromaDB et Sentence-Transformers. | Hook `after_step` ; Slot `prompt_sections` ; Service `rag`. | `custom` (rollback/fork vectoriel chirurgical) |
| **`axiom.living_memory`** | Distillation symbolique de faits, croyances (observations) et modèles mentaux d'entités. | Hook `after_step` (garde d'époque) ; Service `living_memory`. | `step_keyed_table` (`Facts`, `Observations`, `Mental_Models`) |
| **`axiom.options`** | Tableau des options que les mods laissent réduire, et profils (Léger, Équilibré, Complet). | Service `options` ; Slot ouvert `axiom.options:entries`. | Aucune |
| **`axiom.relations`** | Ce que chaque personnage pense du joueur et pourquoi, et ce qu'il fait dans son dos. | Slots `output_fields` (`relations`), `prompt_sections`, `recorded_changes`, `character_notes` ; Service `relations`. | `events` (`Event_Log`) |
| **`axiom.providers`** | Pilotes d'inférence (Gemini, Claude, OpenAI, Venice, Fireworks, OpenRouter, Ollama, OpenAI-compatible) et tests de connexion. | Slot `axiom.turn:llm_backend` ; Slot ouvert `axiom.providers:drivers`. | Aucune (stateless) |
| **`axiom.illustrations`** | Génération visuelle par tour (Stable Diffusion / ComfyUI / Gemini Image) avec garde d'époque. | Hook `after_step` (callback post-commit) ; Service `illustrations`. | `custom` (nettoyage/copie PNG au rewind/fork) |
| **`axiom.ui.web`** | Serveur HTTP local et SPA Web Tabletop / Studio. | Service `web_ui` ; Slots ouverts `side_panel`, `settings_tab`, `action_button`. | Aucune |
| **`axiom.ui.qt`** | Interface graphique desktop native PySide6. | Service `qt_ui` ; Slots ouverts `sidebar_widget`, `settings_tab`. | Aucune |
| **`axiom.cli`** | Aventure textuelle interactive dans le terminal (`axiom play`). | Service `cli_play`. | Aucune |
| **`axiom.help_system`** | Fenêtres d'aide intégrée, infobulles et raccourci F1 (compatible headless sans PySide6). | Service `help_system` ; Slot `axiom.help_system:contributions`. | Aucune |
| **`axiom.sillytavern`** | Importateur de fiches personnages SillyTavern (`.png` / `.json`). | Service `sillytavern`. | Aucune |
| **`community.survival`** *(exemple, désactivé par défaut)* | Faim, soif et sommeil : le narrateur signale repas et nuits, le moteur tient les compteurs et prévient le joueur. | Slots `prompt_sections`, `output_fields`, `side_panel` ; Hook `response_parsed`. | `events` (`Event_Log`) |
| **`community.market`** *(exemple, désactivé par défaut)* | Des prix qui bougent à chaque tour ; on achète et on vend avec l'argent du personnage. | Hook `after_step` ; Slots `prompt_sections`, `side_panel`, `action_button`. | `versioned_kv` |
| **`community.duel`** *(exemple, désactivé par défaut)* | Des combats joués aux dés avant le récit ; le jet s'affiche dessous. | Slots `prompt_sections`, `output_fields`, `final_text_filter`. | `events` (`Event_Log`) |
| **`community.stray_dog`** *(exemple sans code, désactivé par défaut)* | Un chien à trois pattes qui suit le joueur dans n'importe quel univers. | `data/entities`, `data/prompts` | Aucune |
| **`community.noir_narrator`** *(exemple sans code, désactivé par défaut)* | Le narrateur raconte comme dans un polar. | `data/prompts` | Aucune |

---

## 4. Guide de Référence pour l'Auteur de Mod

Pour concevoir un mod, l'auteur dispose de quatre méthodes complémentaires :

### A. Génération assistée par LLM
```bash
axiom mod generate "Ajoute une mécanique de soif qui augmente lors des déplacements dans le désert"
```
Le moteur prépare les fichiers dans un dossier temporaire (`<cache>/staged_mods/`, ou `<AXIOM_DATA_DIR>/staged_mods/` si `AXIOM_DATA_DIR` est défini), valide le manifeste et affiche le diff coloré avant confirmation. À l'application (`apply_generated_mod`), `test_mod` (validation statique, tests unitaires du mod, courte partie scriptée) est exécuté avant l'installation dans le dossier des mods utilisateur. En cas d'échec, l'IA peut recevoir l'erreur et corriger son mod (« Demander à l'IA de corriger » dans les applications) : la nouvelle version est de nouveau montrée et attend votre accord.

L'IA écrit un mod sans code quand du contenu suffit, et un mod avec code (jauges qui bougent seules, dés, panneaux web…) sinon. Lisez le code avant d'accepter : il s'exécute sur votre ordinateur avec vos droits.

### B. Sans aucun code
```bash
axiom mod new monauteur.horreur --type content
```
crée un mod fait uniquement de fichiers texte, écrits comme ceux d'un univers (voir `universe-format.md`) :
```
monauteur.horreur/
├── mod.toml
└── data/
    ├── lore/moon.md             # du lore
    ├── stats/definitions.toml   # des jauges ; parameters.start = valeur de départ
    ├── rules/madness.toml       # « quand Sanity tombe à 0, Mind devient Mad »
    ├── entities/hermit.toml     # des personnages
    ├── locations/map.toml       # des lieux et les chemins entre eux
    ├── items/lantern.toml       # des objets (avec une description : le narrateur la lit)
    ├── events/eclipse.toml      # des événements à une heure donnée
    └── prompts/style.md         # des consignes au narrateur
```
Le contenu s'ajoute à toutes les parties tant que le mod est actif, quel que soit l'univers ; les fichiers de l'univers ne changent jamais. Sur le même identifiant, l'univers gagne, puis le premier mod de l'ordre. Quand le mod est éteint, son contenu n'est plus utilisé ; ses jauges et ses personnages reviennent tels quels quand on le rallume, et un objet que quelqu'un possède reste. Tout autre fichier dans `data/` est refusé par `axiom mod test`. Un mod avec du code peut aussi avoir un dossier `data/`.

Un mod ne connaît pas la carte de l'univers où il est joué : écrivez `start` pour « l'endroit où commence le joueur », au bout d'un chemin, comme `parent_id`, ou comme `Location` d'un personnage. Les chemins vont dans les deux sens. Un événement dont l'heure est déjà passée quand on allume le mod a lieu au tour suivant. Un mod ne peut pas apporter de personnage joueur.

### C. Échafaudage manuel & développement en direct
```bash
# 1. Créer le squelette de projet
axiom mod new monauteur.mafeature --type slot

# 2. Lancer la boucle de développement à chaud
axiom mod dev ~/AxiomAI/mods/monauteur.mafeature/

# 3. Valider, tester et empaqueter en archive .axmod
axiom mod validate ~/AxiomAI/mods/monauteur.mafeature/
axiom mod test ~/AxiomAI/mods/monauteur.mafeature/
axiom mod pack ~/AxiomAI/mods/monauteur.mafeature/
```

### D. Modèle canonique d'un fichier `main.py`
```python
from axiom.kernel.context import ModContext

def init(ctx: ModContext) -> None:
    # 1. Dire au narrateur où on en est, à chaque tour
    def consigne_soif(turn_ctx):
        return {"position": "system", "text": f"SOIF : {ctx.store.get(turn_ctx, 'soif', 0)}/100 (100 : meurt de soif)."}

    ctx.contribute_slot("axiom.turn:prompt_sections", consigne_soif)

    # 2. Lire ce que le narrateur dit s'être passé. L'IA peut répondre n'importe quoi : ignorer ce qui n'a pas de sens.
    def a_bu(value, turn_ctx):
        if value is True:
            ctx.store.set(turn_ctx, "soif", 0)

    ctx.contribute_slot("axiom.turn:output_fields", {
        "name": "a_bu",
        "schema": False,  # un exemple de la valeur
        "instruction": "true seulement si le joueur a bu dans cette réponse.",
        "handler": a_bu,
    })

    # 3. Compter soi-même, à la fin de chaque tour, d'après le temps passé
    def after_step(turn_ctx):
        hours = turn_ctx.elapsed_minutes / 60
        ctx.store.set(turn_ctx, "soif", min(100, round(ctx.store.get(turn_ctx, "soif", 0) + 4 * hours)))

    ctx.register_hook("axiom.step:after_step", after_step)

    # 4. Le montrer au joueur (site et bureau). Du texte simple.
    ctx.contribute_slot("axiom.ui.web:side_panel", {
        "id": "monauteur.thirst", "title": "Soif",
        "render": lambda session: f"{ctx.store.get(session, 'soif', 0)}/100",
    })
```
et dans `mod.toml` : `[dependencies]` `"axiom.turn" = ">=1.0.0"`, `[storage]` `soif = { policy = "versioned_kv" }`, et les hooks
et slots utilisés dans `[contributes]`.

Des mods à lire : `community.market` (boutons, panneau, argent), `community.duel` (dés, ligne sous le récit),
`community.survival` (jauges, alertes). `axiom/kernel/api.py` donne la liste des hooks et des slots, avec ce que chacun reçoit.

### E. Données de sauvegarde
```toml
[storage]
faim = { policy = "versioned_kv" }     # petites valeurs : ctx.store
repas = { policy = "events" }          # un historique : ctx.journal

[schema]                               # seulement si le mod a ses propres tables SQL
version = 2
migrate = "tables:migrate"             # migrate(conn, from_version) : une étape à la fois
```
Valeurs et événements suivent les retours en arrière et les copies de partie, sans code dans le mod.

```python
ctx.store.set(turn_ctx, "faim", 40)           # pendant un tour ; dans un panneau ou un bouton, donner `session`
ctx.store.get(session, "faim", 0)
ctx.journal.register_reducer("repas", lambda nombre, event: nombre + 1, 0)   # dans init
ctx.journal.emit(turn_ctx, "repas", {"plat": "soupe"})                      # un dictionnaire
ctx.journal.state(turn_ctx, "repas")
```
Une liste qui grandit, ou dans laquelle on cherche, mérite une table du mod :
```toml
[storage.rumeurs]
policy = "step_keyed_table"
step_column = "turn_id"
columns = ["rumeur_id", "save_id", "turn_id", "texte"]
id_column = "rumeur_id"
id_autoincrement = true
create = "tables:create"               # create(conn) : CREATE TABLE IF NOT EXISTS ...
```
On y écrit pendant un tour avec `turn_ctx.write_batch.stage_op(lambda conn, save_id, turn_id: conn.execute(...))`, sans `commit`,
`close` ni `executescript` : Axiom écrit tout le tour, ou rien. Ne jamais ouvrir soi-même le fichier de la partie.

- Ne rien garder dans une variable Python : un retour en arrière, une copie de la partie ou un redémarrage ne la suivraient pas.
- Quand un mod avec `[schema]` a monté sa version, l'ancienne version du mod refuse la partie.
- Des données hors de la base (des fichiers) demandent `ctx.register_storage(nom, rewind_callback=..., fork_callback=...)`.

### F. Suivre ce qui change hors d'un tour
Le hook `axiom.session:on_narrative_edited` prévient quand un texte déjà joué est modifié, régénéré ou remplacé par une autre variante ; `axiom.session:on_state_edited` quand une sauvegarde est corrigée ou une histoire canonisée.

### G. Recommander des mods pour un univers
```toml
# universe.toml
[mods]
"community.survival" = ">=1.0"
```
Le joueur est prévenu au début de la partie s'il en manque un ; rien n'est imposé.

### H. Laisser le joueur réduire une option

Une option coûte quelque chose (des consignes plus longues, une demande de plus, de la mémoire) et apporte quelque chose.
Déclarez-la dans le slot `axiom.options:entries` ; le mod `axiom.options` l'affiche dans les réglages et la range dans les profils
(Automatique, Léger, Équilibré, Complet, et ceux du joueur) :

```python
from axiom.options import SLOT, option_value

ctx.contribute_slot(SLOT, {
    "name": "weather_report", "title": "Météo rappelée à chaque tour", "normal": True, "light": False,
    "saves": ["prompt"], "loses": "L'IA oublie plus souvent la météo.",
})
# puis, chaque fois qu'il le faut :
if option_value("mon.mod:weather_report", True):
    ...
```

`normal` vaut `True`/`False`, un nombre (avec `min`, `max`) ou un des `choices` ; `light`, `balanced`, `full` et `local` (IA locale,
en Automatique) le remplacent dans un profil. Sans `axiom.options`, `option_value` rend la valeur normale. Pour traduire les
textes : `option_mon_mod_weather_report` et `option_mon_mod_weather_report_loses` dans les `locales/` du mod.

Une ligne sur la fiche d'un personnage, dans toutes les interfaces : slot `axiom.world:character_notes`
(`fn(db_path, save_id, player_id) -> {entity_id: {"title", "text", "detail", "tone"}}`), comme `axiom.relations`.

### I. Le tour, étape par étape

| Quand | Ce que le mod peut faire |
| --- | --- |
| `axiom.kernel:collect_intents` | Ajouter l'action d'un personnage qu'il joue. |
| `axiom.step:gather_context` | Lire l'état du monde (`all_stats`, `history`, `total_mins`). |
| slot `axiom.turn:prompt_sections` | Dire quelque chose au narrateur. |
| slot `axiom.turn:stream_filter` | Changer le texte pendant qu'il s'affiche, morceau par morceau : un morceau peut couper un mot. |
| slot `axiom.turn:output_fields` | Lire ce que le narrateur rapporte (`handler(value, turn_ctx)`). |
| slot `axiom.turn:final_text_filter` | Changer le texte fini (`fn(text, turn_ctx)`). |
| `axiom.step:response_parsed` | `elapsed_minutes` est connu ; les stats n'ont pas encore bougé. |
| `axiom.step:arbitrate_mutations` | Les stats et les règles se décident. |
| `axiom.step:after_step` | Tout est décidé, rien n'est encore écrit : compter, enregistrer. `new_time` est la date du jeu. |

`turn_ctx` contient `save_id`, `turn_id`, `player_entity_id`, `user_input`, `narrative_text`, `all_stats` (`{id: {stat: texte}}`, bonus
passagers compris), `elapsed_minutes`, `write_batch`, `llm`. Donner à un champ une valeur du même type, et ne jamais remplacer
`all_stats`, `history` ni `write_batch` : Axiom le refuse et coupe le mod.

- **Changer une stat** : `turn_ctx.write_batch.stage_event("stat_change", {"entity_id": qui, "stat_key": "Gold", "delta": -5}, target_entity=qui)`,
  ou `"stat_set"` avec `"value"`. Regarder d'abord si la stat existe : chaque univers a les siennes.
- **Les objets** : les demander au narrateur ; ne pas appeler le service `inventory` pendant un tour.
- **Le hasard** : `random.Random(f"{save_id}:{turn_id}")`, pour qu'un tour rejoué donne le même tirage. Une copie de la partie a un autre
  `save_id` : pour y garder les mêmes tirages, ranger la graine dans `ctx.store`.
- **Décider avant le récit** : une IA à qui on demande « gagne-t-il ? » dit oui. Tirer d'abord, donner le résultat au narrateur
  (`community.duel`).
- **Une autre version d'un texte** (`turn_ctx.is_regeneration`) refait les consignes et appelle `final_text_filter`, mais ni les champs ni
  les hooks du tour : n'y rien écrire, relire ce que le tour avait enregistré.
- **Un texte changé après coup** (`axiom.session:on_narrative_edited`) : écrire avec `ctx.journal.emit_at(..., step=edit.turn_id)`.

### J. Boutons, panneaux, réglages

Un panneau est `{"id", "title", "render": fn(session) -> str, "order"}`, un bouton `{"id", "label", "on_click": fn(session) -> str | None, "order"}`.
Du texte simple : ni HTML ni Markdown. Ils n'ont ni stats ni date : enregistrer dans `after_step` ce qu'ils doivent montrer. Un clic entre
deux tours devrait laisser un ordre que le tour suivant exécute (`community.market`) : il s'annule alors avec lui.

`title` et `label` peuvent être une fonction sans argument, appelée à chaque affichage : `lambda: tr("monmod_titre", default="Market")`
suit la langue du joueur. Les textes sont dans `locales/en.json`, `locales/fr.json`... (`{"title": nom du mod, "description": ...,
"monmod_titre": ...}`).

Réglages : slot `axiom.ui.web:settings_tab`, `{"id", "title", "fields": [{"key", "label", "type": "text" | "number" | "bool", "default"}]}` ;
les lire avec `ctx.config.get("key", defaut)`. Pour le bureau seul, `axiom.ui.qt:sidebar_widget` et `axiom.ui.qt:settings_tab` prennent une
classe de widget, jamais un widget déjà construit.

### K. Travaux longs, autres mods, patchs

**Un travail de fond** (une demande de plus à l'IA, une image) part une fois le tour écrit, et renonce si le joueur est revenu en arrière :
```python
from axiom.epoch import get_session_epoch_manager

def travail(llm, db_path, save_id, turn_id, epoch):
    texte = llm.complete([{"role": "user", "content": "..."}]).narrative_text
    with get_session_epoch_manager(save_id).guarded_write(epoch) as valide:
        if valide and not ctx.should_stop():
            ctx.store.set_at(db_path, save_id, "page", texte, step=turn_id)

def after_step(turn_ctx):
    args = (turn_ctx.llm, turn_ctx.db_path, turn_ctx.save_id, turn_ctx.turn_id, turn_ctx.epoch)
    turn_ctx.write_batch.post_commit_callbacks.append(lambda: ctx.spawn_job(travail, *args))
```
`set_at`, `get_at` et `emit_at` ne servent qu'à cela et aux textes modifiés ; pendant un tour, prendre les versions sans `_at`.

**Les autres mods.** `ctx.register_service("moi.des", Des())` propose quelque chose ; `ctx.get_service("moi.des")` le prend, **au moment de
s'en servir** (dans `init`, l'autre mod n'est peut-être pas encore là), et peut rendre `None`. Une dépendance facultative :
`"moi.des" = { version = "*", optional = true }`. Pour ouvrir son propre slot : `[provides_slots]` `"moi.suivi:jauges" = "collect"`, puis
`ctx.get_slot_entries("moi.suivi:jauges")`. `[ordering] after = ["axiom.world"]` fait passer vos hooks après les siens.

**Les patchs** (`ctx.patch(cible, type, fonction)`) sont le dernier recours : ils dépendent de l'intérieur d'un autre mod, et ne se coupent
qu'au prochain lancement. `before(*args, **kwargs)` rend `None` ou de nouveaux `(args, kwargs)` ; `around(original, *args, **kwargs)` rend le
résultat ; `after(resultat, *args, **kwargs)` rend le nouveau résultat. Déclarer le mod qui contient la cible dans `[dependencies]`.

**Remplacer tout le tour** (`axiom.kernel:execute_step`) : seul le dernier mod de l'ordre le joue, et tout ce qui vient ci-dessus de
`axiom.turn` disparaît. Presque toujours, les slots suffisent.

### L. Ce qu'Axiom interdit

Un mod qui plante, ou qui laisse quelque chose d'absurde, est coupé avec sa raison ; ce qu'il a fait du tour est annulé et la partie continue.
Pas de `sys.exit()`, pas de `signal`, pas de connexion à soi au fichier de la partie. `axiom mod test` joue quelques tours, revient en arrière
et copie la partie : cela prouve qu'il n'abîme rien, pas qu'il fait ce que vous voulez. C'est à écrire dans `tests/`.

### M. Modifier un mod existant

Dans la fenêtre des mods, « Modifier avec l'IA… » écrit une autre version d'un mod que vous avez installé, d'après une demande en mots simples.
Vous lisez ce qui change, puis vous l'installez ou non ; la version remplacée reste dans le dossier des mods, sous le nom
`.<id du mod>.replaced`. Un exemple fourni avec Axiom est modifié en copie (`my.survival`), qui prend sa place
et repart de zéro : dans une partie en cours, elle ne reprend pas ce que l'exemple avait enregistré. Les fichiers cachés (`.env`, `.git`...) ne sont
jamais envoyés à l'IA. Les mods officiels ne se modifient
pas ainsi : demander un nouveau mod.

### Limites actuelles
- Les parties de test utilisent une fausse IA scriptée : essayez aussi votre mod avec un vrai modèle.

---

## 5. Gestion des Dépendances et Licence

- **Dépendances Python (`[python].requires`) :** Les mods déclarent leurs dépendances Python dans `mod.toml`. Le chargeur vérifie statiquement ces dépendances au démarrage et désactive gracieusement le mod avec un avertissement si des packages manquent (Règle D-7), sans lancer d'installation `pip` cachée.
- **Mod de secours (`[ordering] fallback_for`) :** un mod qui fournit un rôle (`provides = ["turn_pipeline"]`) peut ajouter `fallback_for = ["turn_pipeline"]` : il est chargé dès qu'aucun autre mod ne fournit ce rôle, même s'il est désactivé par défaut, sauf si l'utilisateur l'a coupé lui-même. S'il y en a plusieurs, l'ordre de l'utilisateur décide.
- **Licence des mods :** pour le moment, tout mod doit être distribué sous AGPL-3.0-or-later, comme le projet.

---

## 6. Commandes CLI pour le Store et la Gestion des Mods

```bash
# Lister les mods installés, leur état et version d'API
axiom mods list

# Activer ou désactiver un mod (ex. l'exemple community.survival)
axiom mods enable community.survival
axiom mods disable community.survival

# Installer un mod reçu (fichier .axmod ou dossier), puis le retirer
axiom mods install monmod.axmod
axiom mods uninstall monauteur.monmod
# (ou, dans l'application : Mods > « Installer depuis un fichier… » et « Retirer »)

# Repartir de tout, ou du minimum (un chat et une IA)
axiom mods preset all
axiom mods preset minimal

# Magasins : un site qui contient un fichier axiom-store.json. Un site, un dossier ou un projet GitHub suffit comme adresse
axiom mods store add https://github.com/quelqu-un/ses-mods
axiom mods store list
axiom mods search "froid"               # dans les magasins ajoutés, ou dans un seul avec --repo ADRESSE
axiom mods install moi.grand_froid      # pareil ; --repo est nécessaire si plusieurs magasins le proposent

# Ouvrir son magasin : écrit axiom-store.json pour les mods d'un dossier, à mettre en ligne
axiom mods store build mon-magasin --name "Mon magasin"

# Mettre à jour les mods installés depuis un magasin (plus haute SemVer compatible axiom_api)
axiom mods update --repo https://example.org/mods

# Lancer en mode sans échec (--safe-mode se place AVANT la sous-commande)
axiom --safe-mode play universes/Myria
```

Le format de la liste et l'hébergement gratuit : [Les magasins de mods](https://frosoore.github.io/AxiomAI/app/fr/stores.html). En Python :
`axiom.kernel.stores` (`open_store`, `offered`, `build_store`).

---

## 7. Tests et État Actuel

Pour les tests d'un mod, `axiom.testing.mod_fakes` fournit un faux jeu (`FakeContext`, `fake_turn`, `stat_changes`) :
ni sauvegarde, ni IA, ni autre mod.

* **Suite de tests automatisés :** Exécuter `bash test.sh` (qui isole les tests d'interface Qt incompatibles en processus partagé). Inclut le harnais Golden Step et les suites de non-régression d'audit.
* **Harnais Golden Step :** 10 tours déterministes via `ScriptedLLMBackend`, suivis d'un Fork en cours de partie, d'un Rewind au tour 8 et d'un Export/Import `.axiomsave` — vérifiés avec un **diff strictement nul** sur toutes les tables runtime enregistrées (`Event_Log`, `State_Cache`, `Snapshots`, `Timeline`, `Fired_Scheduled_Events`, `Active_Modifiers`, `Item_Instances`, `Facts`, `Observations`, `Mental_Models`, `Mod_KV`).
* **Empaquetage Headless (`export_engine.py`) :** le paquet `axiomai-engine` exporté embarque trois mods de base et joue une partie simple tout seul ; la version 1.0.0 n'est pas encore publiée sur PyPI.
* **Mode sans échec :** Le démarrage d'urgence via `axiom --safe-mode <commande>` (ou `--safe-mode` sur `main.py` / `main_web.py`) est opérationnel sur CLI, Qt et Web, tout en préservant vos préférences de mods dans `settings.json` pour le prochain démarrage normal.
