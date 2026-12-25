# Le système de mods (`.axmod`)

*[Read this guide in English](mods.md)*

Axiom AI repose sur une architecture de **micro-noyau extensible** : la majorité des mécaniques de jeu, de l'orchestration narrative, de la mémoire cognitive, des fournisseurs d'IA, de l'aide intégrée, de l'import SillyTavern et des interfaces utilisateur vivent dans des **mods** modulaires (dossiers ou archives ZIP `.axmod`), tandis que le noyau (`axiom/`) fournit le micro-noyau, la persistance SQLite, l'event sourcing, les tours transactionnels et le format des univers.

Ce guide présente l'architecture, les **19 mods officiels + 3 exemples fournis** (`community.survival`, `community.stray_dog`, `community.noir_narrator`), le flux de création pour les moddeurs, les commandes CLI et les limites actuelles.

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

## 3. Répertoire des 19 Mods Officiels (+ 3 Exemples Fournis)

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
| **`axiom.relations`** | Ce que chaque personnage pense du joueur, et pourquoi. | Slots `output_fields` (`relations`), `prompt_sections`, `recorded_changes`, `character_notes` ; Service `relations`. | `events` (`Event_Log`) |
| **`axiom.providers`** | Pilotes d'inférence (Gemini, Claude, OpenAI, Venice, Fireworks, OpenRouter, Ollama, OpenAI-compatible) et tests de connexion. | Slot `axiom.turn:llm_backend` ; Slot ouvert `axiom.providers:drivers`. | Aucune (stateless) |
| **`axiom.illustrations`** | Génération visuelle par tour (Stable Diffusion / ComfyUI / Gemini Image) avec garde d'époque. | Hook `after_step` (callback post-commit) ; Service `illustrations`. | `custom` (nettoyage/copie PNG au rewind/fork) |
| **`axiom.ui.web`** | Serveur HTTP local et SPA Web Tabletop / Studio. | Service `web_ui` ; Slots ouverts `side_panel`, `settings_tab`, `action_button`. | Aucune |
| **`axiom.ui.qt`** | Interface graphique desktop native PySide6. | Service `qt_ui` ; Slots ouverts `sidebar_widget`, `settings_tab`. | Aucune |
| **`axiom.cli`** | Aventure textuelle interactive dans le terminal (`axiom play`). | Service `cli_play`. | Aucune |
| **`axiom.help_system`** | Fenêtres d'aide intégrée, infobulles et raccourci F1 (compatible headless sans PySide6). | Service `help_system` ; Slot `axiom.help_system:contributions`. | Aucune |
| **`axiom.sillytavern`** | Importateur de fiches personnages SillyTavern (`.png` / `.json`). | Service `sillytavern`. | Aucune |
| **`community.survival`** *(exemple, désactivé par défaut)* | Faim, soif et sommeil : le narrateur signale repas et nuits, le moteur tient les compteurs et prévient le joueur. | Slots `prompt_sections`, `output_fields`, `side_panel` ; Hook `response_parsed`. | `events` (`Event_Log`) |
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
    # 1. Contribuer au prompt du tour
    def inject_prompt(step_ctx):
        return {
            "position": "system",
            "depth": 50,
            "text": "Règle spéciale : Le joueur a soif.",
        }
    ctx.contribute_slot("axiom.turn:prompt_sections", inject_prompt)

    # 2. Intercepter des sorties structurées du LLM
    def handle_soif(data, turn_ctx):
        turn_ctx.write_batch.stage_event("soif_update", {"valeur": data})

    ctx.contribute_slot(
        "axiom.turn:output_fields",
        {
            "name": "soif_level",
            "schema": 0,
            "instruction": "Niveau de soif actualisé du joueur (0-100).",
            "handler": handle_soif,
        },
    )

    # 3. Patch chirurgical réversible si nécessaire (désactivation reportée au prochain lancement)
    def patch_prompt(orig_fn, *args, **kwargs):
        messages = orig_fn(*args, **kwargs)
        if messages:
            messages[0]["content"] += "\n(Scorching Desert)"
        return messages
    # La cible est dans un autre mod : le déclarer dans mod.toml pour qu'il soit chargé avant :
    #   [dependencies]
    #   "axiom.turn" = ">=1.0.0"
    ctx.patch("mods.axiom.turn.narrative_prompt:build_narrative_prompt", "around", patch_prompt)
```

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

# Rechercher ou installer depuis un index JSON de Store (--repo ;
# aucun store communautaire hébergé par défaut n'est encore publié)
axiom mods search "survival" --repo https://example.org/axiom-mods/index.json
axiom mods install community.survival --repo https://example.org/axiom-mods/index.json

# Mettre à jour les mods installés (choisit la plus haute SemVer compatible axiom_api)
axiom mods update --repo https://example.org/axiom-mods/index.json

# Lancer en mode sans échec (--safe-mode se place AVANT la sous-commande)
axiom --safe-mode play universes/Myria
```

---

## 7. Tests et État Actuel

Pour les tests d'un mod, `axiom.testing.mod_fakes` fournit un faux jeu (`FakeContext`, `fake_turn`, `stat_changes`) :
ni sauvegarde, ni IA, ni autre mod.

* **Suite de tests automatisés :** Exécuter `bash test.sh` (qui isole les tests d'interface Qt incompatibles en processus partagé). Inclut le harnais Golden Step et les suites de non-régression d'audit.
* **Harnais Golden Step :** 10 tours déterministes via `ScriptedLLMBackend`, suivis d'un Fork en cours de partie, d'un Rewind au tour 8 et d'un Export/Import `.axiomsave` — vérifiés avec un **diff strictement nul** sur toutes les tables runtime enregistrées (`Event_Log`, `State_Cache`, `Snapshots`, `Timeline`, `Fired_Scheduled_Events`, `Active_Modifiers`, `Item_Instances`, `Facts`, `Observations`, `Mental_Models`, `Mod_KV`).
* **Empaquetage Headless (`export_engine.py`) :** le paquet `axiomai-engine` exporté embarque trois mods de base et joue une partie simple tout seul ; la version 1.0.0 n'est pas encore publiée sur PyPI.
* **Mode sans échec :** Le démarrage d'urgence via `axiom --safe-mode <commande>` (ou `--safe-mode` sur `main.py` / `main_web.py`) est opérationnel sur CLI, Qt et Web, tout en préservant vos préférences de mods dans `settings.json` pour le prochain démarrage normal.
