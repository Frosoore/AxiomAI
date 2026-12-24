# ARCHITECTURE — Axiom AI

> **À lire avant d'ajouter ou de modifier une feature** (humain ou assistant IA / Gemini CLI).
> Ce document explique **où va le code**, **les règles à respecter** et **pourquoi**. Le respecter
> évite que la logique de jeu se disperse dans l'UI et garde le moteur réutilisable.

---

> **Cap long terme (2026-09-26) : Axiom devient « noyau minimal + mods ».** La vision, les
> garde-fous contre les dérives et l'ordre des travaux sont dans
> [`maintenance/Mods/DOC.md`](maintenance/Mods/DOC.md). Ce document-ci décrit l'état **actuel** ;
> toute refonte du tour, du rewind ou des saves doit aller dans le sens de cette vision.

## TL;DR (les 5 règles d'or)

1. **La logique de jeu vit dans `axiom/` et dans les mods métier (`mods/`).** Pas dans `mods/axiom.ui.qt/ui/`, pas dans `workers/`.
2. **`axiom/` est headless : il ne doit JAMAIS importer Qt (PySide6), ni `mods.`, ni `ui/`, ni `workers/`.**
3. **La dépendance est à sens unique : `mods/axiom.ui.qt/ui/` et `workers/` importent `axiom/`, jamais l'inverse.**
4. **Une seule source de vérité par feature.** Un worker Qt est une **coquille fine** qui lance la
   logique du moteur dans un thread et relaie sa progression — il ne contient pas la logique lui-même.
5. **Pour utiliser un helper côté moteur, on le DÉPLACE dans `axiom/`** (on ne fait pas
   `from workers... import` depuis `axiom/`).

Vérifier qu'on n'a rien cassé :
```bash
bash test.sh
.venv/bin/python debug/startup_check.py
```

---

## Les couches

```
axiom/                ← LE MOTEUR & NOYAU. Headless, zéro Qt, zéro import `mods.`.
  ├── kernel/         ← Chargeur de mods, résolveur DAG, registre hooks/slots/services,
  │                     ModContext, patcher `@patchable`, KV store (`Mod_KV`), store/testeur.
  ├── storage_registry.py ← Registre déclaratif unique des tables & gestionnaires externes
  │                     (rewind, fork, cleanup, export).
  ├── session.py      ← Orchestration de session, `TurnWriteBatch`, époques de session.
  ├── mod_data.py     ← Mods sans code : lore, stats, règles et consignes d'un dossier `data/`, ajoutés aux parties.
  ├── turn_contract.py  ← Contrat d'un tour narratif : `TurnStepContext` (donné au pipeline installé) et `TurnResult` (rendu).
  └── ...             ← Backends LLM, SQLite/Event Sourcing, Universe-as-Code, CLI.
mods/                 ← LES MODS OFFICIELS & TIERS (`.axmod` ou dossiers).
  ├── axiom.world/          ← Règles (`RulesEngine`), entités et stats.
  ├── axiom.turn/           ← Le tour : `arbitrator.py`, `narrative_prompt.py`, `regenerate.py` (slots `prompt_sections`, `output_fields`, `llm_backend`).
  ├── axiom.minimal_chat/   ← Pipeline de secours minimal (`--safe-mode` / tout décoché).
  ├── axiom.companion/      ← Mode Compagnon : le héros IA décide de son action.
  ├── core.stat_dynamics/   ← Modificateurs temporels et évolution passive des stats.
  ├── axiom.time/           ← Temps causal, calendrier, Timeline, Chronicler.
  ├── axiom.inventory/      ← Inventaire et conteneurs imbriqués.
  ├── axiom.rag/            ← Mémoire vectorielle locale (ChromaDB + BM25).
  ├── axiom.living_memory/  ← Faits, observations, modèles mentaux.
  ├── axiom.providers/      ← Pilotes LLM (Ollama/Universal + 6 providers cloud).
  ├── axiom.illustrations/  ← Génération d'illustrations (SD/ComfyUI/Gemini).
  ├── axiom.ui.qt/ui/       ← Interface Qt6/PySide6 (vues, dialogues, ModsDialog, style).
  ├── axiom.ui.web/         ← Interface Web : `server.py` (serveur HTTP local, API JSON) et `static/` (pages : `index.html`, `app.js`, `style.css`).
  ├── axiom.cli/            ← Mod pont pour `axiom play`.
  ├── axiom.mod_creator/    ← Création de mods par IA (service `mod_creator`).
  ├── axiom.help_system/    ← Infobulles, F1 « Expliquer cette page », annuaire d'aide.
  ├── axiom.sillytavern/    ← Import de cartes SillyTavern.
  └── community.survival/   ← Mod d'exemple communautaire (désactivé par défaut).
workers/              ← Le PONT threading Qt. QThread/QRunnable qui exécutent la logique du
                        moteur hors du thread principal et relaient la progression en signaux Qt.
core/                 ← Utilitaires applicatifs partagés (localization `core/locales/*.toml`,
                        univers embarqués). NON-moteur.
main_web.py           ← Lanceur de l'interface Web (démarre via `axiom.ui.web`).
main.py               ← Point d'entrée GUI Qt (démarre via `axiom.ui.qt`).
```

Le moteur s'utilise **sans Qt** via l'API publique `Session` :
```bash
python -m axiom.cli play <univers.axiom>     # text-adventure terminal
```
```python
from axiom import Session, Universe
from axiom.config import load_config
from axiom.session import resolve_llm_backend
sess = Session("univers.db", save_id, llm=resolve_llm_backend(load_config()))
sess.take_turn("J'ouvre la porte.", on_token=print)   # streaming
```

---

## Comment marche un tour (le pipeline)

`Session.take_turn(...)` est **la seule « machine à jouer un tour »**, partagée par le GUI Qt, le serveur Web (`mods/axiom.ui.web/`) et le CLI :

1. reconstruit l'historique depuis l'`Event_Log` (source canonique) ;
2. laisse les mods ajouter l'action des personnages qu'ils jouent (hook `axiom.kernel:collect_intents`, ex. le héros d'`axiom.companion`) ;
3. délègue au pipeline de tour installé (`mods/axiom.turn/`, ou `mods/axiom.minimal_chat/` en repli minimal) qui orchestre `ArbitratorEngine` : collecte de contexte/RAG, sections de prompt des mods, **streaming** LLM, validation/règles/modifiers, commit transactionnel (`TurnWriteBatch`), puis jobs post-commit ;
4. renvoie un `TurnResult`.

Côté GUI Qt, `workers/narrative_worker.py` (`NarrativeWorker`) **enveloppe** cet appel dans un QThread.
Côté Web, `mods/axiom.ui.web/server.py` l'appelle sur un serveur HTTP local avec streaming SSE vers `static/app.js`.
Côté CLI, `axiom/cli/play.py` l'appelle directement. **Même code moteur**, trois frontends.

### Progression : callbacks, pas signaux Qt

Le moteur ne connaît pas Qt. Il expose des **callbacks** (`on_token`, `on_status`,
`on_hero_decision`). C'est le worker qui les **mappe vers des signaux Qt**. C'est le patron à suivre
pour toute logique longue.

---

## Où mettre une nouvelle feature ? (arbre de décision)

- **Logique de jeu / simulation / appel LLM / accès DB ?**
  → Implémente-la dans `axiom/` (méthode sur `Session`, ou nouveau module `axiom/xxx.py`).
  → Si elle est longue/bloquante et appelée par le GUI, ajoute un **worker-coquille** dans `workers/`
    qui la lance dans un QThread et relaie la progression (callbacks → signaux).
  → Branche l'UI dans `mods/axiom.ui.qt/ui/` (widgets + connexions de signaux).

- **Pure présentation (widget, dialogue, style, layout) ?**
  → `mods/axiom.ui.qt/ui/` (ou `mods/axiom.ui.web/`) uniquement. Pas de logique de jeu dedans.

### Exemple — le patron worker-coquille (à copier)

```python
# axiom/  : la logique, headless, testable, callbacks de progression
class Session:
    def do_something(self, arg, *, on_status=None, on_token=None):
        if on_status: on_status("Travail en cours…")
        ...  # LLM / DB / règles
        return result

# workers/  : coquille Qt fine — threade + relaie, AUCUNE logique métier
class SomethingWorker(QThread):
    status_update = Signal(str)
    token_received = Signal(str)
    done = Signal(object)
    def __init__(self, session, arg): super().__init__(); self._s, self._a = session, arg
    def run(self):
        res = self._s.do_something(self._a,
                                   on_status=self.status_update.emit,
                                   on_token=self.token_received.emit)
        self.done.emit(res)
```
Modèles existants à imiter : `workers/narrative_worker.py`, `workers/vector_worker.py`.

---

## ⚠️ Code encore NON migré dans le moteur (à terme, à porter dans `axiom/`)

Seul le **cœur de simulation + la boucle de tour** est dans `axiom/`. Ces features-là contiennent
encore de la logique **côté app** (Qt). **Quand tu touches l'une d'elles, l'idéal est d'en porter la
logique dans `axiom/`** (patron coquille ci-dessus) plutôt que d'en rajouter dans le worker :

> **🔴 IMPÉRATIF : cette table doit rester à jour.** C'est la source de vérité de ce qui reste à
> migrer. **Dès que tu portes une feature dans `axiom/`, retire sa ligne ici** (et inversement, si tu
> ajoutes une nouvelle logique côté app en attendant de la porter, ajoute-la). Une table périmée
> envoie le prochain dev (ou Gemini CLI) porter du code déjà porté, ou ignorer du code à porter —
> c'est exactement le désordre que ce document existe pour éviter. Mettre la table à jour fait partie
> de la migration, ce n'est pas optionnel.

| Feature (logique encore côté app)            | Fichier                              | Destination moteur visée |
|----------------------------------------------|--------------------------------------|--------------------------|
| Sauvegarde/chargement complet Studio (`LoadFullUniverseTask` / `SaveFullUniverseTask`) et canonisation (`CanonizeStoryTask`) | `workers/db_tasks.py` | `axiom/db_helpers.py` / `axiom/canonize.py` (coquille fine) |
| Import SillyTavern côté worker Qt (`_run_import_st`) | `workers/import_export_worker.py` | `mods/axiom.sillytavern/` |

Dernier lot porté (B4) : création entité joueur → `axiom/db_helpers.py::create_player_entity`,
régénération de variante → `axiom/regenerate.py` (stockage ; texte écrit par le pipeline, hook
`axiom.kernel:regenerate_step`) (+ méthode `Session.regenerate_variant`),
Mini-Dico → `axiom/mini_dico.py`, file multijoueur → `axiom/multiplayer.py::ActionQueue`.
(Depuis `4d11fca`, le tour multijoueur de l'app passe par `Session.take_turn_multiplayer` —
résolution simultanée ; `ActionQueue` reste une API moteur publique, plus utilisée par l'app.)
`workers/chronicler_worker.py` (coquille morte, jamais instancié — le Chronicler tourne dans
le moteur depuis le Pilier 5) a été **supprimé** le 2026-06-10 (feu vert utilisateur).

(Les autres `*Task` de `workers/db_tasks.py` qui ne font que **lire** la DB s'appuient déjà sur
`axiom/db_helpers.py` / `axiom/events.py` — ce ne sont pas de la logique à porter.)

---

## Carte des emplacements (ancien → actuel)

Les anciens modules monolithiques ont été déplacés dans `axiom/` ou extraits en mods sous `mods/` :

| Tu cherches…            | C'est maintenant…                                    |
|-------------------------|------------------------------------------------------|
| `ui/*`                  | `mods/axiom.ui.qt/ui/*`                              |
| `core.arbitrator`       | `mods/axiom.turn/arbitrator.py`                      |
| `core.chronicler`       | `mods/axiom.time/chronicler.py`                      |
| `core.rules_engine`     | `axiom/rules.py` (`RulesEngine`)                      |
| `core.time_system`      | `mods/axiom.time/time_system.py`                     |
| `core.config`           | `axiom.config`                                       |
| `core.paths`            | `axiom.paths`                                        |
| `core.logger`           | `axiom.logger`                                       |
| `core.localization`     | `core.localization` (+ locales dans `mods/*/locales`)|
| `database.schema`       | `axiom.schema` + `axiom.storage_registry`            |
| `database.event_sourcing` | `axiom.events`                                     |
| `database.checkpoint`   | `axiom.checkpoint`                                   |
| `database.modifier_processor` | `mods/core.stat_dynamics/modifiers.py`         |
| `database.presets`      | `axiom.presets`                                      |
| `llm_engine.base`       | `axiom.backends.base`                                |
| `llm_engine.*_client`   | `axiom.backends.*` + `mods/axiom.providers`          |
| `llm_engine.vector_memory` | `axiom.memory` + `mods/axiom.rag`                 |
| `llm_engine.prompt_builder` | `axiom.prompts` + `mods/axiom.turn/narrative_prompt.py` |
| `workers.db_helpers`    | `axiom.db_helpers`                                   |

---

## Pourquoi tout ça ?

- **Réutilisable** : le moteur tourne en GUI Qt (`main.py`), en serveur/web (`main_web.py`), en CLI (`axiom play`), ou en script Python — même code, sans Qt.
- **Testable** : pas de `QApplication`, les tests moteur sont rapides et déterministes.
- **Cleanup pas cher** : tant que la logique reste dans `axiom/` (et pas éparpillée dans l'UI),
  reprendre/refondre/déplacer une feature est trivial.
- **Distribution (en place depuis le 2026-06-10)** : le moteur est publié sur PyPI sous le nom
  **`axiomai-engine`** (`pip install axiomai-engine` → `import axiom`), **sans split** : on reste en
  mono-repo, c'est le `pyproject.toml` à la racine qui n'emballe que `axiom/`. Voir la section
  « Packaging & distribution » ci-dessous.

## Packaging & distribution (où sont les trucs)

Le moteur `axiom/` est conçu comme un **package pip-installable** publié sur PyPI : **`axiomai-engine`**
(les noms `axiom`, `axiom-engine` et `axiomai` étaient pris/refusés). Le nom d'**import** reste
`axiom`. L'app Qt n'est **pas** distribuée — elle vit ici comme vitrine du moteur.
*(L'export embarque trois mods de base dans `axiom/bundled_mods/` : `axiom.minimal_chat`, `axiom.providers`, `axiom.cli`, sans écran Qt. La version 1.0.0 n'est pas encore publiée.)*

| Quoi | Où |
|------|-----|
| Recette du package (n'emballe QUE `axiom/`, deps moteur, commande console `axiom`) | `pyproject.toml` (racine) |
| Version du package (source de vérité **unique**) | `axiom/__init__.py::__version__` |
| Guide intégré pour les utilisateurs de la librairie | `axiom.help` (objet, défini dans `axiom/__init__.py`) |
| Utilitaire de release : export PyPI-ready + bump de version + build | `export_engine.py` (racine) |
| Tests du packaging (dont garde anti-import app) | `tests/test_packaging.py` |
| Historique/décisions de l'étape | `maintenance/features/feature-packaging-pip/` |

**Règles qui en découlent :**
- Nouvelle dépendance tierce dans `axiom/` ⇒ l'ajouter dans **`pyproject.toml`** (le package)
  **ET** `requirements.txt` (l'app). Jamais de Qt dans les deps du package.
- Ne **jamais** modifier `__version__` à la main : passer par `export_engine.py --bump`.
- Publier une release : `python export_engine.py --bump patch|minor|major --build`
  puis `twine upload dist/axiomai-engine/dist/*` (compte PyPI côté mainteneur).

## Ce qu'il NE faut PAS faire

- ❌ Mettre de la logique LLM/DB/règles dans un worker ou un widget « parce que c'est plus rapide ».
- ❌ `from workers... import` ou `from ui... import` depuis `axiom/` (casse le headless — un test le détecte).
- ❌ Réimplémenter dans un worker une logique déjà dans le moteur (duplication = drift).
- ❌ Importer Qt dans `axiom/`.
- ❌ Recréer `core/arbitrator.py` & co : ils ont déménagé sous `axiom/` ou `mods/` (cf. table).
- ❌ Ajouter une dépendance tierce au moteur sans la déclarer dans `pyproject.toml`
  (sinon le package PyPI casse à l'install chez les utilisateurs).
