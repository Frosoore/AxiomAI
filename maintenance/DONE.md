# DONE — tickets clos

Récapitulatifs des tickets traités. Les tickets restent numérotés dans
`PENDING.md` (liste des tickets ouverts) pour préserver la numérotation.

> **Note numérotation (2026-06-07, TICKET-022).** Le lot « temps causal » du
> 2026-06-06 avait réutilisé les numéros TICKET-010/011/012, déjà pris par le lot
> « Save Management » du même jour. Pour lever l'ambiguïté, les cinq tickets temps
> causal ont été renumérotés **TICKET-TC1 → TC5** (le contenu est inchangé). Les
> tickets TICKET-010/011/012 désignent désormais sans ambiguïté le lot Save
> Management. Plusieurs de ces tickets TC ont été révisés par la review du
> 2026-06-07 (cf. `PENDING.md`, lot TICKET-015→022).

---

- **Tickets fermés au nettoyage du 2026-12-25** (vérifiés dans le code et dans `collab/compte2/rapports/`) :
  - **057** : aide intégrée réécrite pour les nouveaux écrans, sept tutoriels, manuel ;
  - **061** : plus d'infobulle en anglais dans l'atelier ;
  - **067** : les tests de son sont lancés à part (reste noté dans 059) ; **070** : repris dans 069 ;
  - **157** : interfaces du bureau et du site refaites (`bureau.md`, `studio.md`) ;
  - **159** : guides français complets ;
  - **166** : essais restants repris dans 062, défauts dans 169 et 174 ;
  - **167** et **170** : mods bizarres et modpacks éprouvés (`mods.md`, `modpacks.md`) ;
  - **171**, points 1, 2, 3, 5, 6, 9 et 10 : carte, atelier, règles en phrases, relations, comptes du tour, mémoire, mode court.
- **La mémoire marche sur une installation neuve** (2026-12-25) : `tokenizers` 1.0 est incompatible avec `chromadb`, borné à `<1`.
- **Magasins de mods** (2026-12-25) — chacun peut ouvrir le sien : un dossier en ligne avec `axiom-store.json`, écrit par
  `axiom mods store build`. On l'ajoute par l'adresse du site, d'un dossier ou d'un projet GitHub/GitLab (`axiom/kernel/stores.py`),
  puis on le parcourt et on installe, dans la fenêtre, le navigateur ou le terminal. Empreinte vérifiée, mods officiels jamais
  remplacés, aucune mise à jour sans l'utilisateur. Tests : `tests/test_mod_stores.py`.
- **Documentation en deux espaces** (2026-12-25) — l'application (`docs/app/`, publiée sous `/app/en/` et `/app/fr/`) et le moteur
  (`docs/`, qui garde `/en/` et `/fr/`), reliés entre eux ; page d'accueil avec deux portes.
- **TICKET-065** (clos le 2026-12-25) — le curseur « tension du monde » du studio agit enfin sur le monde hors champ :
  une seule clé écrite (`world_tension_level`), l'ancienne reste lue.

## Lot Hindsight 072→082 — clos 2026-06-19/20 (commités)

Cluster issu du chantier Hindsight (mémoire moteur). Tous **commités** (072→076 :
`18d52fb`/`2965279` ; 077→081 : `c97633e` ; 082-7.8 : `ba71d81`). Détails par dossier dans
`maintenance/hindsight-*/`, `ticket-072-lore-semantic/`, `qa-hindsight-2026-06-19/`.

- **TICKET-072 — Lore Book sémantique + link expansion.** `VectorMemory.sync_lore` (embed turn 0,
  idempotent) + `query(chunk_type/exclude_chunk_type, entry_id)` ; arbitrator `_fetch_relevant_lore`
  sémantique → `_expand_lore` (catégorie/mots-clés partagés, budget 2) → repli mots-clés si embedding
  indispo ; le lore survit au rewind. Suite 908 verte, doc Sphinx EN+FR.
- **TICKET-073 — Focus boost RAG.** `focus_terms` de `memory.query` enrichis des noms des persos en
  scène (lecture id→nom avant la requête, cap 5).
- **TICKET-074 — Rewind restaure les `Active_Modifiers`.** Table `Modifier_Snapshots` +
  `snapshot_modifiers`/`rollback_modifiers` (option A : snapshot par tour) → buffs/débuffs rétablis à
  l'état du tour cible.
- **TICKET-075 — Rewind « dé-tire » les `Fired_Scheduled_Events`.** Colonne `fired_turn_id` + purge
  des lignes tirées après le tour cible.
- **TICKET-076 — Résidu legacy retiré.** Champ mort `config.chronicler_interval` supprimé
  (`load_config` filtre les clés inconnues → vieux settings OK).
- **TICKET-077 — Consolidation bornée.** `consolidate(..., max_existing=N)` : on ne passe plus toutes
  les croyances au LLM, seulement celles pertinentes pour le batch (sujets des nouveaux faits +
  récentes). Poste de coût n°1 du mode living maîtrisé.
- **TICKET-078 — Cache d'index BM25 par save.** Invalidé sur changement du `count()` de chunks ;
  tokenisation + IDF réutilisées tant que le corpus est stable. Dégradation inchangée sans `rank_bm25`.
- **TICKET-079 — Lectures faits/croyances optimisées.** `LIMIT` poussé en SQL (sans filtre entité) +
  chargement unique borné `max_turn_id`, priorisation on-scene/récents en mémoire (fin du M+1 scan/tour).
- **TICKET-080 — Alignement fait↔id robuste.** `insert_facts` renseigne `fact_id`/`turn_id` sur les
  `Fact` réellement insérés et renvoie la liste alignée (fin du `zip(facts, new_ids)` fragile).
- **TICKET-081 — `Trend` déterministe sur les croyances.** `observations.compute_trend` (fenêtres
  15/45 tours, ratio de densité ; zéro LLM, axe `turn_id` → correct au rewind), injection prompt sur
  signal directionnel seulement, **vue GUI** « Explorer la mémoire » (`ui/memory_browser.py`), doc
  Sphinx EN+FR. +7 tests.
- **TICKET-082 — Features Hindsight non portées.** **§7.8 modèles mentaux : PORTÉ** (2026-06-20,
  `hindsight-mental-models/` — `axiom/mental_models.py` + `axiom/reflect.py`, refresh LLM mode Vivant,
  rollback turn-keyed, injection `Profile:`, toggle GUI + onglet browser + i18n ×10 + doc) **sans**
  l'agent tool-calling complet. **§7.9 directives/persona** et **§7.5 extraction temporelle** :
  **fermés wontfix** (redondants avec Basic Prompt/personas/missions B-3 ; Axiom raisonne en `turn_id`,
  pas en dates calendaires). Restes QA Hindsight 2 toujours ouverts → TICKET-083/084/085 (PENDING).

---

## TICKET-071 — Fin de la classe « connexion sqlite non fermée » (workers)

**Statut :** clos le 2026-06-14 (branche `dev-win-compat`).

Suite logique du fix moteur `schema.py::_ClosingConnection`. Les 8 derniers
`with sqlite3.connect(...) as conn:` non-fermants côté app passés en `closing()` :
`workers/db_worker.py` ×6 (read-only ou `commit()` explicite) et
`workers/import_export_worker.py` ×2 (`commit()` aux l.247/355).

**Pas que de l'hygiène :** `db_worker` save-univers appelle `sync_source_if_any()` (qui
recompile/replace le `.db`) *juste après* le bloc — l'ancien handle resté ouvert aurait
verrouillé le `.db` sous Windows (WinError 32). Donc vrai fix Windows. Sur Linux : aucun
changement de comportement (handle libéré plus tôt). Tests `db_worker`/studio OK, suite verte
(761 sous Linux le 2026-06-14, cf. `TICKET-062-windows-support/CHANGELOG.md` suite 3).

---

## TICKET-026 — `parse_tool_call` : résilience confirmée

**Statut :** clos le 2026-06-09, décision utilisateur. Le comportement **résilient** est conservé :
sur un bloc JSON de tool-call malformé/tronqué, `axiom/backends/base.py::parse_tool_call` renvoie
`(texte, None)` au lieu de lever `LLMParseError` — un tour narratif n'est jamais interrompu par un
JSON cassé (adapté au setup Gemini réel). Les tests `tests/test_llm_base.py` étaient déjà alignés.
**Aucun changement de code.**

---

## TICKET-027 — Creator Studio sur univers-dossier : sync db → source

**Statut :** résolu le 2026-06-09 (Pilier 2, Phase 8).

**Problème :** depuis Universe-as-Code, un univers importé/installé vit en dossier source
(`universe.toml` + cache `.axiom-cache/universe.db`) et le Hub fait éditer le **cache** au Creator
Studio. Les modifs Studio ne remontaient pas dans l'arbo texte (« le texte est la vérité » violé) et
auraient été écrasées au prochain refresh de définition.

**Fix :** `axiom/library.py::sync_source_from_db` — après chaque écriture de définition côté app
(`save_full_universe`, `save_universe_meta`, les 7 `Populate*Task`, `DeleteEntityTask`), l'arbo
texte est réécrite en miroir depuis le `.db` : décompilation vers un dossier temporaire puis
copie + purge des fichiers orphelins (`.axiom-cache/` et `.git/` jamais touchés), entités
`origin='runtime'` exclues de l'export, hash de cache mis à jour (pas de recompilation parasite).
Non bloquant : un échec de sync logge un warning sans faire échouer la sauvegarde Studio.

**Tests :** `tests/test_dev_hotreload.py::TestStudioSyncSource` (5, dont un bout-en-bout worker Qt
offscreen et un round-trip compile(source resynchronisée) == définition du db).

---

## TICKET-004 — Réviser le doc d'upgrade : §5.3 Étape 3 (abstraction Qt/paths)

**Statut :** clos le 2026-05-23. Révision purement documentaire (aucun code modifié).

**Problème :** la prémisse de l'Étape 3 du Pilier 1 (§5.3 de
`AXIOM_AI_UPGRADE_DETAILS.md`) était erronée — elle décrivait `core/paths.py`
comme « Qt-friendly » et préconisait un split `EngineConfig`/`AppConfig`.

**Vérifications faites (grep, 2026-05-23) :**
- `axiom/paths.py`, `axiom/logger.py`, `axiom/config.py` : pur stdlib, **zéro Qt**,
  déjà importables headless (config.py le dit dans son docstring).
- Chemins **codés en dur à l'import** : `~/.config/AxiomAI`, `~/.cache/AxiomAI`,
  `~/AxiomAI` (`axiom/paths.py`).
- `AppConfig` mélange champs moteur + UI mais reste 100 % Python.
- `axiom.config.GLOBAL_DB_FILE` importé comme **constante** par `ui/hub_view.py`,
  `ui/setup_view.py`, `ui/settings_dialog.py`.
- `tests/test_config.py` patche `axiom.config._CONFIG_FILE` / `_CONFIG_DIR`.

**Corrections apportées à `AXIOM_AI_UPGRADE_DETAILS.md` :**
1. §5.1 — suppression de la puce fausse « paths Qt-friendly » + note de révision
   expliquant le vrai constat (chemins codés en dur).
2. §5.2 — commentaire de l'arbre cible sur `config.py` mis à jour (split abandonné).
3. §5.3 Étape 3 — réécrite : constat corrigé, justification de l'abandon du split,
   décision validée (injection des chemins via `Session(..., data_dir=...)` en
   Étape 4) ; prémisse d'origine conservée en `<details>` pour historique.
4. Tableau récap (§16) — ligne `core/config.py` « Split EngineConfig/AppConfig »
   barrée + marquée abandonnée.

**Décision actée :** l'Étape 3 ne bloque pas l'Étape 4 ; le split de config est
reporté/abandonné sauf besoin avéré ; l'injection des chemins est portée par
l'API `Session`.

---

## TICKET-005 — Finir l'injection de chemins (`data_dir`) du Pilier 1

**Statut :** clos le 2026-05-23 — **absorbé** dans le plan (pas d'action directe restante).

**Problème :** suite de TICKET-004. `Session(data_dir=...)` était censé porter
l'injection des chemins, mais lecture intégrale du code (`session.py`, `arbitrator.py`,
`memory.py`, `config.py`, `paths.py`, `logger.py`, `narrative_worker.py`,
`tabletop_view.py`, `test_session.py`) a montré que le sujet recouvre **deux**
problèmes distincts :
- **P — rangement des fichiers** : chemins gelés à l'import ; `data_dir` ne couvre
  que la VectorMemory et n'est jamais exercé (l'app lit `VECTOR_DIR` en direct).
- **U — deux « machines à jouer un tour » en parallèle** : `Session.take_turn` est
  débranchée ET plus pauvre que le `NarrativeWorker` (pas de décision héros
  Companion, source d'historique différente). Le « simple wrapper worker→Session »
  du plan d'origine n'est donc pas simple.

**Résolution :** redécoupé en plan révisé `AXIOM_AI_UPGRADE_DETAILS.md` **§5.3-bis,
Étapes 5→8** :
- Étape 5 — injection des chemins (P), risque bas + test ;
- Étape 6 — parité de `Session` (héros Companion, historique unifié) ;
- Étape 7 — adoption par le worker (U), run-testé ;
- Étape 8 — CLI sur `Session`.

**Décision de design actée (Étape 5) :** hybride pour `settings.json` + `global.db`
— machine-globaux par défaut (GUI inchangée, clé API saisie une fois), surcharge
explicite (`config_dir` distinct de `data_dir`) pour l'isolement total (tests,
embedders). Note : sandboxer ≠ éphémère.

→ Le travail concret se poursuit donc dans `B1-pilier1-engine-headless/` (Étape 5).

---

## TICKET-002 — State_Cache jamais mis à jour entre les tours

**Statut :** résolu (code) le 2026-05-23 — attente feu vert pour commit.
Détail complet : `maintenance/TICKET-002-state-cache-sync/`.

**Diagnostic :** l'`ArbitratorEngine` écrit les events dans `Event_Log` mais jamais
dans la table `State_Cache`, qui n'est rafraîchie que par `rebuild_state_cache`
(load de session / rewind). La sidebar lit `State_Cache` → stats figées au load.
Snapshots jamais pris dans l'app (`take_snapshot_async` sans site d'appel) → un
rebuild par tour serait O(historique²).

**Fix :** `EventSourcer.update_state_cache(save_id, events)` — UPSERT incrémental des
events stat du tour sur les entités touchées (sémantique identique à un rebuild,
modifiers toujours appliqués à la lecture). Appelé dans l'arbitrator juste après
`append_events_batch`. Tests : `tests/test_event_sourcing.py::TestUpdateStateCache`
(4 cas dont parité avec `rebuild_state_cache(force_full=True)`). 55 tests verts
(event_sourcing + arbitrator + checkpoint + modifier).

**Découverte connexe → TICKET-006 :** les events `chronicler_update` ne sont pas
matérialisés par `_apply_event` (bug distinct).

---

## TICKET-001 — Rework tests : lisibilité, couverture, organisation

**Statut :** résolu (code, SANS suppression) le 2026-05-23 — attente feu vert commit.
Détail complet : `maintenance/TICKET-001-rework-tests/`.

**Décision utilisateur :** option 1 sans suppression — docstrings + noms
auto-documentants sur `tests/`, migration des `debug/test_*.py` utiles (copie),
DEPRECATED.md sur les doublons, **rien supprimé** (suppression → TICKET-003).

**Lot A :** docstrings (condition → résultat) ajoutées sur les 22 fichiers de
`tests/` (~330 tests), quelques renommages ciblés, 1 ligne morte retirée dans
`test_chronicler.py`. Noms déjà majoritairement auto-documentants.

**Lot B :** audit des 8 `debug/test_*.py` (→ `debug/DEPRECATED.md`). Couverture
unique migrée en pytest : `tests/test_localization.py` (la localisation n'avait
aucune couverture) et `tests/test_universe_meta.py` (round-trip params LLM).

**Vérif :** `pytest tests/` → **347 passed**, 7 failed + 5 errors **tous
pré-existants connus** (persona_global ; 6× phase6 `_sync_current_form` ; 5×
ambiance pytest-qt absent). Zéro régression.

---

## TICKET-010 — UI/UX Save Management (Multisélection, Raccourcis, Menu Contextuel)

**Statut :** clos le 2026-06-06.

**Réalisations :**
- **Multisélection :** Activation de `QAbstractItemView.ExtendedSelection` sur la liste des sauvegardes dans `setup_view.py`.
- **Raccourcis clavier :** Ajout de la gestion de Ctrl+A (sélection de tout), des touches directionnelles (Ctrl+Up/Down) pour l'extension de la sélection, et de la touche "Delete" pour la suppression multiple.
- **Correction du bug de suppression multiple :** La suppression nécessitait auparavant deux confirmations car la liste était modifiée de manière asynchrone sans attendre la fin des tâches de base de données. Corrigé en s'assurant de la synchronisation via les signaux.
- **Interaction Souris :** Double-clic pour lancer une sauvegarde ("Play"), et ajout d'un menu contextuel (clic droit) offrant les actions "Play", "Rename" et "Delete".

---

## TICKET-011 — Bug persistance des variantes & Condition de course LoadFullUniverseTask

**Statut :** clos le 2026-06-06.

**Problème :** Le jeu générait des choix de premiers messages aléatoires ou affichait le même message sur toutes les sauvegardes après une tentative de rustine via `Universe_Meta`. Le problème racine était une condition de course lors du chargement d'une sauvegarde :
- `TabletopView` appelait en parallèle `load_session_history(save_id)` et `load_full_universe()`.
- L'ancienne tâche `LoadFullUniverseTask` sélectionnait *automatiquement* la sauvegarde la plus récente si `save_id` n'était pas fourni.
- Cela écrasait l'historique correct chargé par `load_session_history` avec l'historique d'une potentielle autre sauvegarde (ou un historique vide), forçant `TabletopView` à recréer et réinsérer un nouveau premier message à chaque rechargement.

**Fix :** `load_full_universe` accepte désormais le `save_id` explicite et ne tente plus de deviner la sauvegarde la plus récente quand l'identifiant est fourni. L'historique n'est plus écrasé à tort, le premier message n'est pas réécrit, et les choix de variantes de l'utilisateur sont persistés nativement dans l'Event Log pour chaque sauvegarde individuellement.

---

## TICKET-012 — Bug d'enregistrement de la réponse de l'IA (AttributeError)

**Statut :** clos le 2026-06-06.

**Problème :** Les messages générés par l'IA s'affichaient bien à l'écran grâce au streaming, mais disparaissaient définitivement après un rechargement de la sauvegarde.
L'erreur provenait d'un crash silencieux (intercepté mais entravant la logique) lors de l'enregistrement dans la base de données au sein de `process_turn`. 
L'arbitrator tentait d'accéder à `user_message.content` alors que `user_message` est transmis sous forme de chaîne de caractères (`str`). Ce crash empêchait l'appel à `append_events_batch()`.

**Fix :** Remplacement de `user_message.content` par `user_message` lors de l'appel au `Timekeeper` dans `axiom/arbitrator.py`. L'historique complet, incluant la réponse générée, est maintenant enregistré correctement dans la base de données.

---

## TICKET-TC1 — Temps causal : Persistance de l'horloge in-game

**Statut :** clos le 2026-06-06. *(révisé 2026-06-07 — TICKET-019 : les deux insertions `Timeline` par tour de voyage ont été fusionnées en une seule.)*

**Réalisations :**
- L'arbitrator enregistre désormais l'heure avancée dans la table `Timeline` immédiatement après avoir calculé les `elapsed_minutes` via le modèle de temps ou le fallback (`scene_pace`).
- Les insertions liées aux voyages spatiaux utilisent désormais cette heure actualisée pour enregistrer l'entrée dans la chronologie.

---

## TICKET-TC2 — Temps causal : Avancement + Chronicler dans le Moteur

**Statut :** clos le 2026-06-06.

**Réalisations :**
- La vue `TabletopView` ne maintient plus un compteur de temps factice local (`self._current_time += elapsed_minutes`).
- Elle relit simplement l'heure depuis la base de données.
- L'instanciation et le déclenchement du `ChroniclerEngine` ont été déplacés de l'interface graphique (`_on_turn_complete`) vers le moteur headless, directement à la fin de `Session.take_turn`.

---

## TICKET-TC3 — Temps causal : Modèle Temps Spécifique (Time Model)

**Statut :** clos le 2026-06-06. *(révisé 2026-06-07 — TICKET-016 : le réglage était mort, `Session._time_llm` n'était jamais câblé ; il est désormais construit depuis `resolve_time_model`.)*

**Réalisations :**
- Ajout de l'option `Time Model` dans les paramètres (sous `Extraction Model`) via `config.py` et `settings_dialog.py`.
- L'appel spécifique au `Timekeeper` dans l'arbitrator utilise dorénavant ce modèle, ce qui permet de conserver la fiabilité du double appel LLM sans surcharger le modèle principal de narration avec des requêtes chronophages.

---

## TICKET-TC4 — Temps causal : Rythme du Chronicler (Tours)

**Statut :** clos le 2026-06-06. *(⚠️ REMPLACÉ le 2026-06-07 — TICKET-018 : le déclenchement en tours est revenu à un déclenchement basé sur les **minutes in-game** par franchissement de palier, pour restaurer le bénéfice « un long voyage déclenche le Chronicler ». L'approche « tours » décrite ici n'est donc plus en vigueur.)*

**Réalisations (historiques) :**
- Changement de la logique interne du `ChroniclerEngine`.
- Au lieu de comparer l'heure locale (minutes) avec un seuil en tours (provoquant un déclenchement quasi à chaque tour), il s'appuie désormais directement sur le numéro du tour (`turn_id % interval`).

---

## TICKET-TC5 — Temps causal : Nettoyage et Cohérence

**Statut :** clos le 2026-06-06.

**Réalisations :**
- Le fichier mort `workers/timekeeper_worker.py` a été définitivement supprimé.
- Alignement du `scene_pace` du Timekeeper fallback dans `arbitrator.py` avec la spec (ajout de `conversation` et `montage`).

---

## TICKET-015/016/018/019/020/021 — Temps causal : correctifs issus de la review du 2026-06-07

**Statut :** clos le 2026-06-07. Issus de la grosse review du Pilier 5 (cf. `PENDING.md`).
Vérifié : suite de tests ciblée **215 passed** (arbitrator, chronicler, config, modifier,
session, localization, event_sourcing, checkpoint, cli_play, narrative_worker, db_worker_timeline…),
zéro régression. La suite *complète* segfault toujours sur le TICKET-008 pré-existant (torch+Qt
hors `main.py`), sans rapport.

- **TICKET-016 (bug) — réglage « Time Model » câblé.** `Session._time_llm` est désormais construit
  en lazy depuis `resolve_time_model(cfg)` quand aucun `time_llm` explicite n'est fourni (patron
  identique au `hero_llm`), avec repli sur le backend principal en cas d'erreur. Le Timekeeper utilise
  enfin le modèle configuré (`axiom/session.py::_resolve_time_llm`).
- **TICKET-015 (design) — Timekeeper rendu désactivable.** Nouveau réglage booléen
  `timekeeper_enabled` (défaut `True`). Quand il est décoché, l'arbitrator **saute le 2ᵉ appel LLM**
  et estime le temps depuis `scene_pace` (table `pace_defaults`). Toggle exposé dans **Fichier →
  Réglages → onglet Général**, case « Horloger IA (temps précis) » (`ui/settings_dialog.py`,
  `axiom/config.py`, libellés `axiom/localization.py` en/fr).
- **TICKET-018 (régression) — Chronicler repassé en minutes in-game.** `should_trigger(current_time,
  previous_time)` redevient à 2 arguments et déclenche par **franchissement d'un palier de
  `chronicler_minutes_interval` minutes** (nouveau réglage, défaut 720 = 12 h, exposé en minutes dans
  l'UI). `Session.take_turn` calcule `previous_time = current_time - result.elapsed_minutes`. Un long
  time-skip déclenche donc une simulation off-screen (bénéfice clé du pilier restauré). `chronicler_interval`
  (tours) conservé en champ legacy pour compat.
- **TICKET-019 (bug) — une seule ligne `Timeline` par tour.** L'insertion `Timeline` est désormais
  unique et placée après la boucle de state-changes ; un tour de voyage enrichit sa description
  (« Traveled to … (km) ») au lieu d'écrire une 2ᵉ ligne.
- **TICKET-020 (propreté) — scaffolding mort retiré.** Commentaire de brouillon + import `get_current_time`
  inutilisé dans `session.py` (l'import est désormais réellement utilisé), et imports morts
  `ChroniclerWorker`/`ChroniclerEngine`/`EventSourcer` dans `tabletop_view._on_turn_complete`.
- **TICKET-021 (tests) — couverture ajoutée + tests cassés réparés.** Les 6 assertions
  `should_trigger` (TypeError 2-args) repassent vertes via la nouvelle signature ; 2 tests arbitrator
  cassés par le 2ᵉ appel LLM réparés (backend Timekeeper distinct dans les helpers) ; 6 nouveaux tests :
  `TestCausalTime` (elapsed→Timeline, toggle off→pas de 2ᵉ appel, ligne Timeline unique au voyage) et
  3 tests de franchissement de palier du Chronicler. `pytest` installé dans le `.venv`.

**Reste ouvert :** TICKET-017 (`major_event_description` inutilisé ; le time-skip §6.4 est partiellement
couvert par TICKET-018 mais le champ reste non consommé) — voir `PENDING.md`.

---

## Lot 2026-06-09 — Pilier 2 (Universe-as-Code) + correctifs tickets

> Session Claude (branche dev). Détail complet : `maintenance/B2-pilier2-universe-as-code/`.

### TICKET-006 — Chronicler : `chronicler_update` matérialisé
`EventSourcer._apply_event` (+ filtre `update_state_cache`) traite désormais `chronicler_update`
(payload `delta|value`, provenance conservée dans le journal) ; `Session.take_turn` rematérialise
`State_Cache` (+`invalidate_stats_cache`) après le run du Chronicler → ses changements de monde
prennent effet. Avant : events silencieusement ignorés, même au `rebuild_state_cache`.
Tests : `tests/test_ticket_fixes.py`.

### TICKET-023 — `Universe.load` lit `universe_name`
`axiom/universe.py` : `meta.get("universe_name") or meta.get("name") or stem`. Le cache compilé
s'appelant toujours `universe.db`, l'ancien code affichait « universe ». Validé sur `ST_Aglae.db`
(« Aglae »). Tests : `tests/test_ticket_fixes.py`.

### TICKET-024 — `Active_Modifiers` isolé par `save_id`
Colonne `save_id` (DDL + FK `Saves` ON DELETE CASCADE pour DB neuves ;
`migrate_active_modifiers_table` = `ALTER ADD COLUMN` pour DB existantes, branchée
`create_new_save`/`load_saves`). Filtrage par save partout : `modifiers.py`
(`add/tick/apply/_fetch`), `arbitrator._fetch_effective_stats`, `hardcore_worker`. Modifiers
réintégrés à l'éditeur de saves. Avant : buffs/debuffs partagés entre toutes les parties d'un univers.
Tests : `tests/test_ticket_fixes.py`, `tests/test_saves_editing.py`, `test_modifier_processor` adapté.

### TICKET-025 — `save_global_personas` ne dispatchait jamais sa tâche
`workers/db_worker.py::save_global_personas` créait la `QRunnable` et connectait son signal mais
oubliait `self._setup_task(task)` (présent dans toutes les autres méthodes) → personas globales
**jamais sauvegardées** (en jeu comme en test). 1 ligne ajoutée. C'est le vrai bug que
`tests/test_persona_global.py` captait (faussement étiqueté « pré-existant connu » depuis TICKET-001).

### TICKET-001 — Rework tests : **réellement complété** (suite verte)
La 1ʳᵉ passe (2026-05-23) avait documenté 3 groupes d'échecs comme « pré-existants connus » au lieu
de les résoudre. Ils le sont maintenant :
- **persona_global** : vrai bug applicatif corrigé (TICKET-025).
- **ambiance** (5) : `pytest-qt` (déjà dans `requirements-dev.txt`) installé dans le `.venv` ; fixture
  corrigée (`AmbianceManager` est un `QObject`, pas un `QWidget` → suppression du `qtbot.addWidget`) ;
  comparaisons de volume en `pytest.approx` (float32).
- **phase6** (6) : tests périmés réécrits sur de **vrais widgets** (API réelle `_sync_stats_from_ui`/
  `_on_row_selected` au lieu de `_sync_current_form`/`_on_entity_selected`), vérifient le vrai
  comportement anti-perte de données (flush UI→données au changement de ligne / collect).
- **test_llm_base** (2, découvert en chemin) : `parse_tool_call` est devenu résilient (renvoie `None`
  au lieu de lever) ; tests alignés sur ce contrat → cf. **TICKET-026** (choix de design à valider).
Vérification : **31/31 fichiers de tests verts** (lancés par fichier ; le run de toute la suite en un
seul process reste le segfault torch+Qt de TICKET-008, limite de harnais, pas une régression).

### Nettoyage `debug/` (2026-06-09, feu vert utilisateur)
Audit reconfirmé : aucune couverture unique à porter (localisation → `tests/test_localization.py`,
params `Universe_Meta` → `tests/test_universe_meta.py`, déjà migrés en TICKET-001). **Supprimés**
(doublons / tests sur mocks ne touchant pas le vrai code / checks filesystem fragiles) :
`debug/test_translations.py`, `test_db_logic.py`, `test_rules_logic.py`, `test_populate.py`,
`test_populate_async.py`, `test_llm_logic.py`, `test_audio_logic.py`, + `debug/DEPRECATED.md`.
**Conservés** (ce ne sont pas des tests automatisés) : `startup_check.py` (garde-fou du contrat
collab), `run_step7_live.py` (harnais live), `db_integrity.py`, `llm_test.py` et
`test_audio_crossfade.py` (outils interactifs manuels).

### TICKET-032 — `llm_verbosity` stocké localisé (bug i18n)
Le Creator Studio écrivait dans `Universe_Meta` le **texte affiché** du combo de verbosité
(`currentText().lower()` → « équilibré » en FR) au lieu de la valeur canonique
(`short`/`balanced`/`talkative`) — d'où le `WARNING: Localization key missing: 'équilibré'`
au tabletop et une logique de verbosité (max_tokens, guidance du prompt) retombant
silencieusement en défaut dès que l'UI n'était pas en anglais. Corrigé (2026-06-10) :
- combo du Studio : valeur canonique en `itemData`, texte = traduction (`retranslate_ui`
  rafraîchit les libellés sans toucher la donnée) ; écriture via `currentData()` ;
- `axiom.localization.canonical_verbosity()` : **migration douce** des univers déjà
  enregistrés — accepte la valeur canonique ou n'importe quel texte localisé (recherche
  inverse dans toutes les langues), inconnu → `balanced` ;
- lecture normalisée dans le Studio (`findData`) et le tabletop (slider + état session).
Tests : `tests/test_localization.py` (+3, dont valeurs historiques FR/ES/DE), smoke
offscreen Studio + tabletop avec un univers legacy « équilibré ».

## Archivage PENDING → DONE (2026-06-10)

Nettoyage demandé par l'utilisateur : les tickets terminés quittent PENDING (index compris)
et laissent leur trace condensée ici. Les quatre entrées ci-dessous n'existaient pas encore
dans DONE ; les autres tickets retirés de PENDING (001, 006, 015/016/018→021, 023→027, 032,
TC1→TC5…) étaient déjà documentés plus haut. Les mentions « attente feu vert commit » de
l'époque sont caduques : l'utilisateur gère git lui-même.

### TICKET-003 — Suppression des modules engine dépréciés (post-Pilier 1)
**✅ Résolu (2026-06-04).** Conditions remplies (parité fonctionnelle + run réel GUI + 236 tests
verts) ; vérifié par grep que le sous-graphe déprécié n'était référencé que par lui-même.
Supprimés : `core/{arbitrator,chronicler,config,localization,logger,paths,rules_engine,
time_system}.py`, `database/{checkpoint,event_sourcing,modifier_processor,presets,schema}.py`,
tout `llm_engine/`, `workers/db_helpers.py`, + les 3 `DEPRECATED.md`. Conservés (vivants) :
`core/{__init__,st_parser,multiplayer_queue}.py`, `database/{__init__,backup_manager}.py`.

### TICKET-007 — Bugs backend Gemini (extraction_model 404 + >5 stop_sequences)
**✅ Résolu.** Deux bugs pré-existants rendant l'app inutilisable en Gemini-only :
(1) `extraction_model` (nom Ollama local) envoyé à l'API Gemini → 404 ; fix
`axiom/config.py::resolve_extraction_model` (gemini → `gemini_model`), adopté par la décision
héros et les 7 sites Populate. (2) 6 stop sequences envoyées alors que Gemini en plafonne 5 →
400 sur tout tour narratif ; fix `_clamp_stop_sequences` dans `complete()`/`stream_tokens()`.
Tests : `test_config.py::TestResolveExtractionModel`, `test_gemini_client.py` (clamp).
Le « reste » de l'époque (quota 429 free tier) est traité depuis par **TICKET-031**
(retry au délai suggéré + ralentisseur + modèle de secours).

### TICKET-008 — Segfault torch+Qt au premier tour narratif
**✅ Résolu.** Cause racine : le 1er encode sentence-transformers sur un QThread importait
paresseusement `torch._dynamo` → `dlopen(libtriton.so)` depuis un thread secondaire sous Qt
→ crash natif. Fix : `axiom/memory.py::preload_embedding_runtime()` appelé sur le thread
principal au démarrage (`main.py`) — le dlopen a lieu sur le main thread, l'usage cross-thread
ensuite est sûr. Test à dents : `tests/test_vector_threading.py` (+ scénario sous-process Qt
offscreen : `nopreload` → 139, `preload` → 0). L'app a depuis tourné en GUI réelle (validations
Pilier 2, 2026-06-09) sans récidive. Séquelle de harnais connue : la suite pytest monolithique
en un seul process segfaulte toujours (limite torch+Qt, d'où les runs par fichier).

### TICKET-022 — Doc : collision de numérotation des tickets dans DONE.md
**✅ Résolu (2026-06-07).** TICKET-010/011/012 désignaient deux lots sans rapport (Save
Management ET temps causal). Les cinq tickets temps causal ont été renumérotés **TC1 → TC5**
(contenu inchangé), note explicative en tête de DONE.md ; 010/011/012 désignent désormais sans
ambiguïté le lot Save Management.

## TICKET-028/029/030/031 — UX Pilier 2 + résilience quota : validés GUI (2026-06-10)

Implémentés les 2026-06-09/10, **validés en GUI réelle par l'utilisateur le 2026-06-10**.
Détail complet dans les dossiers d'étape (TODO/CHANGELOG/DOC) :
- **TICKET-028** (`maintenance/TICKET-028-gui-saves/`) — panneau de gestion des saves dans le
  Setup : Exporter/Importer `.axiomsave`, Dupliquer (= save manuelle), Renommer, Éditer
  (save_state.toml, diff appliqué en `manual_edit`), Supprimer ; fix latent Delete/Rename
  no-op sur saves séparées ; backups `auto_backups/` en un seul fichier.
- **TICKET-029** (`maintenance/TICKET-029-studio-fichiers/`) — onglet « Fichiers » du Creator
  Studio (arbo TOML/MD éditable, save → `refresh_definition` + reload) ; conversion .db plat
  → univers-dossier (`convert_flat_db_to_folder`, saves embarquées migrées, original en .bak).
- **TICKET-030** (`maintenance/TICKET-030-populate-uac/`) — Populate ciblé + prévisualisation
  du diff texte (sandbox, rien d'écrit avant validation) + canonisation in-game (bouton
  « Canoniser… » avec preview, toggle « Canon auto » OFF par défaut).
- **TICKET-031** (`maintenance/TICKET-031-quota-llm/`) — résilience 429 : retry au délai
  suggéré par l'API, ralentisseur req/min, modèle de secours, Populate commité par chunk
  (relance = reprise). Suite directe : TICKET-033 (visibilité des retries + annulation).

## TICKET-033 — Retries visibles + annulation des générations : validé GUI (2026-06-10)

Implémenté puis **validé en GUI réelle par l'utilisateur le 2026-06-10**. Détail complet
dans `maintenance/TICKET-033-annulation-generation/` (TODO/CHANGELOG/DOC).
- **Compte à rebours des retries 429** dans la barre de statut (« Quota exhausted (model)
  — attempt 1/3 — retry in 27s », rafraîchi ~5 s), bascule sur le modèle de secours annoncée.
- **Bouton « ✖ Annuler la génération »** dans la barre de statut, visible seulement quand
  une génération LLM tourne (registre process-wide dans `workers/db_tasks.py`, poll 500 ms
  côté MainWindow — aucune vue à câbler). Annulation **coopérative** : immédiate pendant
  une attente, sinon à la prochaine frontière de chunk ; le travail déjà commité reste
  (cohérent avec la reprise TICKET-031), une preview annulée supprime sa sandbox.
- Mécanique : `GenerationCancelled` + hooks neutres `on_status`/`cancel_event` sur
  `LLMBackend` (zéro Qt), signal Qt `cancelled` distinct d'`error` (pas de popup).

---

## TICKET-034 → 042 — lot QA du 2026-06-10 : tous corrigés le jour même

Bugs trouvés par la revue qualité des features récentes (Pilier 2 / B3 / B4), corrigés en lot
(étape `maintenance/QA-fixes-034-042/`, détail fichier par fichier dans son CHANGELOG).
Constats d'origine complets : voir l'historique git de `PENDING.md` (ajout puis retrait le
2026-06-10). Aucun changement d'architecture — uniquement des bugs contenus.

- **TICKET-034** — `fork_save` ne copiait ni `Active_Modifiers` ni `Fired_Scheduled_Events`
  (buffs perdus, événements re-déclenchés). → copie ajoutée (modifier_id régénéré) + test.
- **TICKET-035** — `populate_events`/`populate_stats` crashaient en IntegrityError sur
  collision d'id (PK). → skip idempotent (events) / désambiguïsation (stats) + tests.
- **TICKET-036** — `unpack_save` gardait le `Save_Meta` de l'exportateur : save importée
  jamais resynchronisée avec la source locale, canonisation cassée. → Save_Meta re-lié à
  l'univers de destination (`definition_hash` vidé → resync au premier lancement) + test.
- **TICKET-037** — la conversion .db plat → dossier exportait le joueur dans la définition.
  → entités `player` (hors héros compagnon) marquées `origin='runtime'` avant conversion,
  purge runtime partagée avec la sync Studio + test (le joueur survit à la resync).
- **TICKET-038** — `with sqlite3.connect()` ne ferme pas la connexion : unlink sous Windows
  cassé (`delete_save`), fuites de handles. → `closing(...)` sur tout le périmètre récent.
- **TICKET-039** — l'export `.axiom` d'un univers-dossier embarquait saves embarquées,
  sidecars WAL et `.git/`. → exclusions + cache purgé des 8 tables runtime + test.
- **TICKET-040** — « Canoniser… » crashait sur les payloads legacy en chaîne brute.
  → garde `isinstance` dans `_recent_narrative`.
- **TICKET-041** — noms d'entités 100 % non-latins silencieusement sautés (`_safe_id` vide).
  → `entity_id_for()` : fallback déterministe `ent_<sha1[:12]>` (idempotence préservée),
  partagé Populate/canonisation + test.
- **TICKET-042** (mineurs regroupés) — cache mtime sur `load_config` (perf `tr()`) ;
  garde « canonisation déjà en cours » + réutilisation des DbWorker existants (Studio) ;
  annulation couvrant les tâches encore en file (registre à la construction) ; i18n
  (court-circuit populate_tab, contaminations fr/es/de) ; suppression d'univers emporte
  sidecars WAL + dossiers vector des saves ; resync au lancement déportée hors main thread
  (`PrepareSaveTask`/`save_prepared`) ; collisions `_safe_filename` du decompiler
  désambiguïsées ; manifest `.axiomsave` échappé ; sidecars debug orphelins supprimés.
  Non traité (volontaire) : retraduction complète des langues secondaires (contenu, pas un bug).

---

## TICKET-043 → 048 — lot QA post-merge du 2026-06-10 : tous corrigés le jour même

Défauts trouvés par la QA post-merge des features de la branche Gemini (Companion Mode +
génération d'images, merge `9814896`), corrigés en lot sur feu vert utilisateur (étape
`maintenance/QA-fixes-043-048/`, détail dans son CHANGELOG). Constats d'origine complets :
historique git de `PENDING.md` (ajout puis retrait le 2026-06-10).

- **TICKET-043** — `"player"` codé en dur dans `session.py` (contexte image + décision du
  Héros) alors que l'id joueur réel est dérivé du nom → contexte silencieusement vide.
  → id résolu depuis les intents du tick (même règle que l'arbitrator) + test.
- **TICKET-044** — artefacts du merge supprimés : `fix_tests.py`, `fix_tests2.py`,
  `refactor_tests.py` (scripts regex one-shot, racine) et 2 PNG 1×1 de dev commités dans
  `assets/<uuid>/` (les vrais assets vivent hors repo).
- **TICKET-045** — un backend image réel en échec retombait sur l'image mock 1×1 (carré
  gris affiché dans le chat, fichiers parasites). → mock réservé au backend `"mock"`,
  échec/backend inconnu → `None` (le GUI ignore proprement) + tests inversés + test backend
  inconnu.
- **TICKET-046** — onglet Illustration : helper `_tr_img` (map fr en dur) supprimé, clés
  `tab_image`/`image_*` ajoutées à `axiom/localization.py` (en+fr), `tr()` partout.
- **TICKET-047** — `_load_history` : le format groupé « SIMULTANEOUS ACTIONS » ne se
  déclenche plus que s'il y a réellement plusieurs intentions dans le tour (avant : toute
  action solo d'un joueur au nom ≠ "Player" le subissait) + test.
- **TICKET-048** — cycle de vie des illustrations (`assets/<save_id>/turn_<n>.png`)
  intégré aux saves : copiées par `duplicate_save` (séparée **et** fork legacy), purgées
  par `delete_save`/`delete_universe_saves`/mort hardcore, embarquées dans `.axiomsave`
  (`pack_save`/`unpack_save`, format compatible dans les deux sens — archive sans assets
  importable, anciens lecteurs ignorent les entrées en plus), tronquées au rewind
  (`Session.rewind` → `truncate_assets_in`, honore le data_dir injecté). Nouveau helper
  `paths.get_assets_dir()` utilisé par le GUI. **Tranché** : seul le chemin `Session`
  génère des images, la file multijoueur (`ActionQueue`) n'en produit pas. +5 tests.

---

## TICKET-009 — Moteur pip-installable : résolu SANS split physique (mono-repo conservé)

**Statut : clos le 2026-06-10** (étape `feature-packaging-pip`), sur demande utilisateur, en
**version légère** : le ticket prévoyait de déplacer `axiom/` sous `axiom-engine/` ; au final un
simple `pyproject.toml` **à la racine** suffit — il déclare le package PyPI **`axiomai-engine`**
(`axiom-engine` et `axiom` étaient déjà pris sur PyPI par d'autres projets ; le nom d'IMPORT
reste `axiom`) et n'emballe **que** `axiom/` (liste d'inclusion explicite). Zéro déplacement, zéro churn de merge, l'app
continue d'importer `from axiom...` comme avant.

**Livré :**
- `pyproject.toml` racine : deps moteur (zéro Qt), `console_script` `axiom = axiom.cli.main:main`,
  version dynamique lue dans `axiom/__init__.py::__version__` (source de vérité unique), licence
  AGPL-3.0-or-later. → `pip install .` / `pip install git+<repo>` installe le moteur seul.
- `axiom.help` : guide de démarrage rapide intégré, affichable/appelable dans tout REPL.
- `export_engine.py` (racine, hors package) : clone le moteur dans un dossier PyPI-ready autonome
  (axiom/ + pyproject + LICENSE + README librairie généré), bump de version (`--bump`/`--set-version`),
  garde anti-fuite (refuse d'exporter si le moteur importe PySide6/ui/workers/core/database),
  `--build` (sdist+wheel), récap twine.
- 15 tests (`tests/test_packaging.py`). Vérifié en réel : wheel construite (ne contient QUE `axiom/`),
  installée dans un venv vierge → `import axiom`, `axiom.help()`, commande `axiom --help` OK ;
  l'export construit aussi en autonome.

**Non repris du ticket d'origine (toujours pas nécessaires) :** `axiom-app/pyproject.toml`,
split prompts.py en sous-modules, `VectorMemory` en Protocol.

## TICKET-052 — `requests` manquant dans `requirements.txt` : corrigé

**Statut : clos le 2026-06-11** (détecté et corrigé pendant la QA post-merge `d77db2b`, étape
`QA-post-merge-pip-images`). `axiom/image_generator.py` importe `requests` directement
(backends SD WebUI/ComfyUI) mais l'app ne le déclarait pas — il n'était installé que par
transitivité via `google-genai`. Fix : `requests>=2.31.0` ajouté à `requirements.txt`,
aligné sur le `pyproject.toml` du moteur (qui le déclarait déjà correctement).

## TICKET-049 — `compile.py` cassé sous Python ≤ 3.12 : corrigé + versions harmonisées

**Statut : clos le 2026-06-11** (étape `QA-post-merge-pip-images`). `axiom/compile.py` (×2)
appelait `Path.read_text(newline="")`, paramètre qui n'existe qu'en Python **3.13+** →
`TypeError` sous 3.11/3.12 (21 tests rouges, toute compilation arbo→.db cassée). Fix : passage
par `path.open("r", encoding="utf-8", newline="")` (dispo depuis toujours), même fidélité LF.
Le bug ne mordait plus localement (venv repassé en 3.14.5 suite à la MAJ Fedora) mais restait
entier pour la lib PyPI annoncée `>= 3.11`. **Version minimale harmonisée partout à 3.11**
(plancher réel : `tomllib`, stdlib 3.11+, utilisé par 6 modules) : `pyproject.toml` et README
disaient déjà 3.11+, `run.sh` corrigé (3.10 → 3.11, message + garde `-lt 11`). Vérifié :
`test_universe_as_code` + `test_source_preview` + `test_packaging` + `test_cli_play` = 66 verts.

## TICKET-051 — Données de jeu perso commitées + trous `.gitignore` : corrigé

**Statut : clos le 2026-06-11** (étape `QA-post-merge-pip-images`, sur feu vert utilisateur).
La branche image-gen (`a03edf5`) avait commité des données de partie personnelles : 10 saves
`saves/Myria/save_*.db` (~1,7 Mo) + 3 illustrations générées `assets/<uuid>/turn_1.png`
(~1,2 Mo). Fix : les 13 fichiers retirés du suivi git (`git rm --cached`, fichiers conservés
sur le disque, suppression **stagée non commitée** — commit à la main de l'utilisateur) ;
`.gitignore` complété avec `/saves/` et `/assets/*/` (les captures à plat d'`assets/` —
creator/main_menu/in_game.png — et les fixtures `tests/data/*.db` restent versionnées,
vérifié par `git check-ignore`).

---

## TICKET-053 — i18n : rework (traductions externalisées, 10 langues complètes)

**Statut : clos le 2026-06-12** (prérequis du chantier doc intégrée). Traductions sorties du
monolithe `axiom/localization.py` (2419 lignes) vers des **TOML par langue** (chargement
paresseux/caché, API `tr()` inchangée, round-trip vérifié) ; **10 langues complétées à 295/295**
(679 clés ajoutées, placeholders cohérents) ; outil de couverture + test. ⚠ Les emplacements
créés ici (`axiom/locales/`, `axiom i18n-check`) ont été **déplacés côté app par TICKET-054**
(le moteur ne traduit plus). Détails : `maintenance/TICKET-053-i18n-rework/`.

---

## TICKET-054 — i18n : séparation des couches (le moteur ne traduit plus)

**Statut : code clos le 2026-06-12** — ⚠ **validation GUI réelle en attente** (changement de
langue + affichage du temps localisé). `axiom/localization.py` + `axiom/locales/` +
`axiom/cli/i18n_cmd.py` **supprimés** ; `fmt_num` → `axiom/textfmt.py` ;
`TimeSystem.get_time_components()` (données + clé de phase) + `get_time_string()` anglais par
défaut. Tout l'i18n vit côté app : **`core/localization.py` + `core/locales/*.toml`** (`tr`,
`SUPPORTED_LANGUAGES`, `canonical_verbosity`, `format_time`, couverture) + outil
`tools/i18n_check.py`. 26 fichiers app rebasculés (imports seuls). Wheel moteur vérifié sans
i18n. 60 passed, collecte 565 tests → 0 import cassé. Détails :
`maintenance/TICKET-054-i18n-engine-gui-split/`.

---

## TICKET-055 — CLI moteur en anglais

**Statut : clos le 2026-06-12** (jamais passé par PENDING — étape directe, archivé ici pour la
numérotation). Le CLI `axiom` (publié dans le wheel) avait son texte user-facing en français ;
traduit FR→EN dans les 5 modules `axiom/cli/*.py` (`help=`/`description=`/`print`/`write`,
boucle `play` incluse), commentaires/docstrings internes laissés en FR. Pas de l'i18n (CLI dev =
anglais). 4 assertions de tests mises à jour, `axiom --help` 100 % EN, 157 tests verts.
Découverte en chemin : TICKET-056. Détails : `maintenance/TICKET-055-cli-english/`.

---

## TICKET-056 — Messages user-facing du moteur en anglais (events `dev` + exceptions)

**Statut : clos le 2026-06-12** (suite de 055). ~30 messages d'exception
(`compile`/`decompile`/`dev`/`library`/`package`/`saves`/`savestore`/`gemini`) + events
`axiom dev` + statuts `populate` + libellé journal « Save importée » traduits FR→EN. Méthode :
liste exhaustive des `raise` (le FR sans accent échappe au grep), traduction par fragments
(placeholders préservés). 5 assertions de tests mises à jour, 166 tests verts. Restent FR hors
périmètre : logs `logger.*` (diagnostic) et l'app `workers/` (couche i18n). Le moteur publié
n'expose plus aucun texte français. Détails : `maintenance/TICKET-056-engine-english/`.

---

## TICKET-058 — Site de doc de la lib `axiomai-engine` (Sphinx)

**Statut : clos le 2026-06-12** — ⚠ **publication en attente** : activer GitHub Pages
(Settings → Pages → Source « GitHub Actions », droits admin Frosoore requis) puis relancer le
job `deploy` raté (le build du merge dans `main` a réussi, seul le déploiement a renvoyé 404
Pages-non-activé). Site Sphinx complet dans `docs/` : **EN + FR** (gettext `.po`, sélecteur de
langue, réf API traduite ~720 chaînes, fallback EN), thème Furo, pages MyST/Markdown, quickstart
+ 6 guides + référence d'API autodoc ; workflow `.github/workflows/docs.yml` (build strict `-W`,
deps lourdes mockées). Au passage : ~100 docstrings publiques du moteur traduites FR→EN, warnings
reST corrigés, `requirements-dev.txt` complété. 621 tests verts. Découverte en chemin :
TICKET-060. Détails : `maintenance/TICKET-058-doc-sphinx/`.

---

## TICKET-060 — `axiom.help` en anglais (angle mort de 055/056)

**Statut : clos le 2026-06-12.** Le guide REPL `axiom.help` (`axiom/__init__.py::_HELP_TEXT`,
publié dans le wheel) traduit FR→EN, docstrings de module/`_Help` inclus, + lien vers le site de
doc (TICKET-058) en pied de guide. Aucun test n'assertait le texte FR (`test_packaging.py`
15 verts). Le moteur publié n'expose plus aucun texte français, REPL compris. Détails :
`maintenance/TICKET-060-help-english/`.

---

## Lot validations GUI — 2026-06-13 (confirmées par l'utilisateur)

**Statut : clos le 2026-06-13.** Tous les chantiers qui traînaient en « ⚠ validation GUI
en attente » ont été **confirmés bons en usage réel par l'utilisateur** ce jour. Seul
TICKET-057 (doc intégrée) reste ouvert — jugée **trop succincte**, à enrichir (cf. PENDING.md).

Items validés et clos :

- **TICKET-062 item 1 — univers Myria par défaut** : installation au 1ᵉʳ lancement OK,
  univers jouable depuis la bibliothèque/Hub. Détails : `maintenance/TICKET-062-univers-par-defaut/`.
- **TICKET-062 item 2 — clés Fireworks bêta** : zéro-config opérationnel (backend `fireworks`
  / `gpt-oss-120b`), bouton « Parcourir… » les modèles + prix OK, rotation OK.
  Détails : `maintenance/TICKET-062-clefs-fireworks/`. ⏰ rappel : clés expirent le 2026-06-30
  → flipper `BUILTIN_KEYS_ENABLED=False` ou renouveler le pool.
- **TICKET-062 item 4 — outil de diagnostic (CLI + GUI)** : Aide → Diagnostic, rapport
  parlant, bouton « Lancer tous les tests » OK. Détails : `maintenance/TICKET-062-outil-diagnostic/`.
- **TICKET-066 — modèles de raisonnement (gpt-oss)** : narration streamée OK, Timekeeper ne
  crashe plus en GUI. Détails : `maintenance/TICKET-066-reasoning-models/`.
- **TICKET-068 — gel du 1ᵉʳ tour (~90 s)** : disparu (`local_files_only=True` sur l'embedding),
  1ᵉʳ token rapide confirmé. Détails : `maintenance/TICKET-068-embedding-offline-stall/`.
- **QA-test-connexion-gemini — `IPv4FirstTransport`** : « Test Connection » répond en ~1 s
  (Gemini + cloud). Détails : `maintenance/QA-test-connexion-gemini/`.
- **feature-cloud-text-providers — onglet « Cloud » multi-fournisseurs** : sélecteur de
  fournisseur OK, clé+modèle persistés par fournisseur (pas de perte au changement).
- **Fix crash Studio « Edit » (Myria)** : le Creator Studio ouvre Myria sans crash
  (`_meta_float` tolérant). TICKET-065 (double casse `world_tension_level`) reste ouvert à part.
- **feature-image-backend-gemini** : génération d'illustration via « Google Gemini (cloud) » OK.
- **TICKET-054 — i18n** : changement de langue + affichage du temps localisé OK in-game.
- **image-backends-locaux** : SD WebUI / ComfyUI testés en réel après redémarrage de reForge (`--api`).
- **B2 Pilier 2 — parcours GUI réel** : couvert par l'usage quotidien (les sous-tickets
  028/029/030/031/033 étaient déjà validés le 2026-06-10) → réserve « parcours GUI » levée.
- **TICKET-050 — fail-fast 429 `limit:0`** : code fait + 38 tests verts ; re-vérif API réelle
  jugée optionnelle, ticket clos.

---

## Lot QA post-17h59 — tickets clos le 2026-09-22

Détails : `maintenance/qa/tickets-092-098-2026-09-22/`.

- **TICKET-093 — XSS web UI** : `escapeHtml` (+ `'`) appliqué à tous les gabarits `innerHTML` qui
  interpolent du contenu LLM/utilisateur/BDD (Hub, setup, Creator Studio, canonize, éditeur de save,
  lobby multijoueur…) ; helpers `statSelectHtml`/`saveInvHolderLabel` échappent eux-mêmes ;
  `formatMarkdown` échappe avant de formater + `safeUrl` (http(s), chemins locaux, images `data:`
  seulement → plus de `javascript:`). Restent non échappés, volontairement : les chaînes `tr()` statiques.
- **TICKET-094 — durcissement serveur web** : plus de `Access-Control-Allow-Origin: *` ; garde
  centralisé `_security_guard` (Host local obligatoire contre le DNS rebinding, Origin/Referer étrangers
  refusés sur POST, Content-Type JSON/multipart exigé sauf 2 routes sans corps) ; gardes anti-traversée
  `startswith` → `is_relative_to`. 8 tests. Reste connu : quelques routes acceptent un chemin
  d'univers absolu du client (`/api/creator/convert`, `/api/universes/delete`) — protégées du CSRF par
  le garde, mais non confinées à la bibliothèque.
- **TICKET-096 — verbosité par défaut** : retour à `balanced` partout (constante moteur, config, CLI,
  signatures moteur/workers, repli UI Qt et web) sur décision utilisateur ; `canonical_verbosity`
  redevenue pure (`default=` fourni par l'appelant, plus de lecture disque).
- **TICKET-097 — `axiom/multiplayer.py`** : docstring corrigée (plus de référence au fichier supprimé),
  `ActionQueue` conservée comme API publique du moteur PyPI (non supprimée : casse d'API + tests) ;
  note ajoutée dans `ARCHITECTURE.md`.
- **TICKET-092 — `libxcb-cursor0` absente** (`ffc09e8`, Frosoore) : le contrôle bloquait le lancement
  même sous Wayland (où Qt n'utilise pas le plugin xcb). Rendu Wayland-aware (`_uses_xcb`) : WARNING
  sous Wayland, FAIL seulement si Qt chargera xcb ; même logique dans `tools/diagnostic.py`. **Clos sans
  test X11 sur décision utilisateur** (pas de machine X11 ; on corrigera si un utilisateur X11 remonte
  un souci).
- **TICKET-098 — clés i18n des stats temporaires** : tout le bloc « Temporary » de l'éditeur de stat
  du Creator Studio web est désormais traduisible (case, aide, « How it moves » + 3 options, « Pace » +
  3 options, valeur de repos, surcharge d'échelle + unités, crash/extend + aides + placeholders, aides
  par type générées en JS). `dyn_kind`/`dyn_crash` réutilisées (textes EN alignés sur les libellés
  réels : « How it moves », « Reset when (crash events) ») + 24 clés `dyn_*` créées, ×10 langues
  (804/804). `temporary`/`dyn_timescale` branchées. Aucune clé orpheline restante.
- **TICKET-095 — le rewind ne défaisait pas l'inventaire** (bug antérieur à `cb9e56d`) : nouvelle table
  additive `Inventory_Snapshots(save_id, turn_id, state_json)` (`axiom/schema.py`), une capture de tout
  l'arbre `Item_Instances` **à chaque tour, même vide** (absence de ligne = tour non capturé, jamais
  « vide »). `axiom/inventory.py` : `snapshot_inventory`, `snapshot_present_inventory`, `inventory_at`,
  `rollback_inventory` (ids d'instance conservés → les sacs gardent leur contenu). Branchements :
  arbitrator (capture du tour précédent avant les changements s'il manque — couvre le tour 0 et les
  saves existantes — puis capture de fin de tour à l'étape 9), `CheckpointManager.rewind`,
  `materialize_state` (tour passé lu depuis le snapshot, drapeau `historical.inventory`), `fork_save`
  (inventaire au tour du fork + snapshots copiés, **fix au passage** : les `instance_id` régénérés
  cassaient l'imbrication), `import_save_state`/`apply_correction` et déplacement manuel web
  (re-capture du tour présent), listes de copie `savestore._RUNTIME_COPY`/`package._RUNTIME_TABLES`.
  Limite assumée : les tours joués avant la mise à jour n'ont pas de snapshot → rewind vers eux =
  inventaire inchangé (comportement d'avant). 11 tests (`tests/test_inventory_rewind.py` + bout en
  bout dans `tests/test_arbitrator.py`). Doc : `docs/guides/saves.md`.
- **TICKET-086 — `fired_turn_id` perdu à l'export/fork** : corrigé + test de garde le 2026-06-21, commité
  dans `c5afb31` ; restait listé dans PENDING par oubli. Détail :
  `maintenance/qa/qa-fs-univers-saves-2026-06-21/`.
- **TICKET-087 — cache compilé Myria commité** : résolu — `universes/Myria/.axiom-cache/` n'est plus
  suivi par git (`git ls-files` vide) et `universes/Myria/.gitignore` l'exclut (`d491365`).
- **TICKET-091 — flake i18n `test_saves_sorting`** : corrigé le 2026-06-22, commité dans `1f48c82` ;
  restait listé dans PENDING par oubli.

---

## Lot « système de mods » — 53 tickets clos entre le 2026-10-03 et le 2026-12-24

Sortis de `PENDING.md` le 2026-12-24, textes conservés tels quels.

| N° | Titre | Résolution |
|----|-------|------------|
| TICKET-088| **`fork_save` ne copie pas** Facts/Observations/Mental_Models/Snapshots/Modifier_Snapshots (mémoire living + snapshots de rewind perdus au fork d'une save embarquée) | ✅ résolu (IDs entiers, remappage sources, summary filtré, fork externe unifié) |
| TICKET-089| **`package._RUNTIME_TABLES` omet** Facts/Observations/Mental_Models **+ `Item_Instances`/`Session_Lore`** (données de partie d'une save embarquée peuvent fuir dans un `.axiom` « définition seule ») | ✅ résolu (`all_runtime_table_names()` utilisé) |
| TICKET-090| **`paths` : `get_universes_dir()` existe désormais** (`axiom/paths.py`, branché dans `play.py`, `main_web.py`, `library.py`) ; reste à migrer les derniers usages de `UNIVERSES_DIR` figé si souhaité | ✅ résolu (core/CLI/Web dynamiques, compat `UNIVERSES_DIR` conservée) |
| TICKET-100| **Rewind web/CLI ne rembobine pas ChromaDB** + ids `uuid4` → rejouer un tour **ajoute un doublon** (le RAG voit le « futur annulé ») | ✅ résolu (handlers déclarés dans `mod.toml` et implémentés dans `storage.py` pour RAG et illustrations) |
| TICKET-101| **Tour échoué ou annulé → `user_input` orphelin + `turn_id` décalé** (2 messages joueur d'affilée au tour suivant) | ✅ résolu (`resolve_tick` restaure l'état et l'UI Qt décrémente `_turn_id`) |
| TICKET-102| **Job mémoire living web sans verrou** : un rewind pendant l'appel LLM laisse des faits de tours annulés | ✅ résolu (`guarded_write` et vérification d'époque dans `_maybe_auto_canonize`) |
| TICKET-103| **`fork_save --turn` copie `Fired_Scheduled_Events` et `Session_Lore` postérieurs au point de fork** | ✅ résolu (filtrage tour N, `fork_item_instances` isolé du futur au tour 0) |
| TICKET-104| **`regenerate.py` : `.replace` d'une consigne absente** → bloc JSON stocké dans les variantes et renvoyé au LLM | ✅ résolu (strip JSON, prompt sections des mods et format `minimal_chat`) |
| TICKET-105| **`_pending_correction` non remise à zéro au rewind** (indice d'un tour annulé réinjecté une fois) | ✅ résolu (`correction_hint` dans `Event_Log`, rembobinable) |
| TICKET-106| **Audit et alignement de l'encapsulation / détachement total du noyau sur l'ensemble des autres mods officiels** | ✅ résolu (Phase 2 vrai déplacement) |
| TICKET-107| **11 clés de traduction manquantes dans les réglages et éditeurs Qt** (`settings_dialog`, `stat_editor`, `entity_editor`) | ✅ résolu (2026-12-24 : 20 textes ajoutés dans les 10 langues, test de garde) |
| TICKET-108| **Robustesse petits LLM (Stheno 8B / KoboldCPP)** : usurpation joueur, fuite macros {{char}}, anti-duplication RAG, sampler min_p | ✅ résolu (agency reminders, règle Epistemic Boundary, macro substitution lore/ST, RAG filtering, tests validés) |
| TICKET-109| **Samplers DRY, initiative physique PNJ & formatage roman** (Stheno v3.4 / KoboldCPP) : samplers DRY, initiative PNJ, novel format | ✅ résolu (DRY sampler params, temp 1.12, format roman sans astérisques, trim_stop, non-blocage des actions physiques PNJ) |
| TICKET-110| **`axiom.minimal_chat` : violation d'encapsulation via accès à `mod_ctx._registry`** | ✅ résolu (interface publique ModContext utilisée) |
| TICKET-111| **Noyau neutre (K12) : résidus JDR et imports LLM dans `axiom/kernel/`** (`KernelStepContext`, `registry.py`, `context.py`, `llm_creator.py`) | ✅ résolu (2026-12-24 : `TurnStepContext`, `StepCancelled`, `kernel/settings.py`, mod `axiom.mod_creator`) |
| TICKET-112| **Harnais Golden : `_canonical_tables` omet les tables déclarées par les mods si appelé isolément** (`golden_harness.py:422`) | ✅ résolu (`_ensure_mod_storage()` appelé au préalable) |
| TICKET-113| **Manifeste de mod : section déclarative `[schema]` du `mod.toml` ignorée au parsing** (`manifest.py`) | ✅ résolu (2026-12-24 : `[schema]` : `version` et `migrate`, vérifiés au chargement) |
| TICKET-114| **Harnais Golden : omission des tables de stockage `custom` (`Observations`, `Mental_Models`, `Item_Instances`, `Active_Modifiers`)** (`golden_harness.py:429`) | ✅ résolu (13 tables peuplées et comparées, fork tour 8, mock 3e réponse, fix CHECK modifiers expirés) |
| TICKET-115| **`Mod_KV` : crash `UNIQUE constraint failed` sur réinsertion après delete + écritures anti-chronologiques permises** (`kv_store.py:46-85`) | ✅ résolu (frontière temporelle max et update sécurisé) |
| TICKET-116| **Tabletop Qt : désynchronisation de l'UI (`_turn_id` incrémenté, historique et chat pollués) en cas de tour échoué** (`tabletop_view.py:760-770`, `1329`) | ✅ résolu (restauration UI dans `_on_worker_error`) |
| TICKET-117| **Tabletop Qt : import inconditionnel de `axiom.help_system` faisant crasher l'app au lancement si le mod est absent** (`main_window.py:94`) | ✅ résolu (pont `help_bridge.py` créé, 27 imports non protégés éliminés, fallback default tr) |
| TICKET-118| **`axiom.minimal_chat` : absence de bascule automatique lors de la désactivation de `axiom.world`** (`minimal_chat/mod.toml`, `loader.py`) | ✅ résolu (promotion automatique de repli, cascade STATE_NEXT_LAUNCH pour mods non-hot) |
| TICKET-119| **Noyau : requêtes SQL directes sur la table `Timeline` d'`axiom.time` dans `axiom/saves.py` et `axiom/db_helpers.py`** | ✅ résolu (time_provider délégué au mod) |
| TICKET-120| **CLI : absence de gestionnaire de sauvegarde automatique (`set_rewind_backup_handler`) lors du rewind** (`play.py`, `saves_cmd.py`) | ✅ résolu (2026-12-24 : `axiom/backup.py`, sauvegarde de secours par défaut avant tout rewind) |
| TICKET-121| **UI Web : 100% de code mort dans les routes de mutation de la mémoire vivante (`main_web.py:356-495`)** | ✅ résolu (désindentation hors du except ImportError, tests passants) |
| TICKET-122| **UI Web : `/api/session/inventory/move` échoue systématiquement en HTTP 400 (`main_web.py:1601` vs `web/app.js:1079`)** | ✅ résolu (compatibilité dest_holder_kind / dest_holder_id, test web validé) |
| TICKET-123| **Pipeline du tour : injection des sections de prompt M6 erronée (`pos == "user"` écrase le reminder système, `"system"` collé après le JSON)** | ✅ résolu (ciblage vrai message user, system avant json, positions de prompt complètes) |
| TICKET-124| **UI Qt : widgets des mods ignorés par `continue` dans `settings_dialog.py:312` et `constants_sidebar.py:131`** | ✅ résolu (2026-12-24 : les onglets Qt viennent des emplacements des mods, plus de copie en dur) |
| TICKET-125| **Providers : `ProvidersService` incomplet pour 5 providers cloud (`claude`, `venice`, `fireworks`, `openai`, `openrouter`)** | ✅ résolu (drivers cloud enregistrés dans ProvidersService) |
| TICKET-126| **Paquet PyPI `export_engine.py` inutilisable sans `mods/`** (note : la vulnérabilité Zip Slip dans `store.py` est **corrigée** via `safe_extract_zip`, Lots 3 & 9) | ✅ résolu le 2026-12-24 (`Mods/phase-5-paquet-autonome/`) ; publication à décider) |
| TICKET-127| **Export d'univers `.axiom` sans modpack recommandé/requis** (`axiom/package.py`) | ✅ résolu (2026-12-24 : `[mods]` dans `universe.toml`, message au début d'une partie) |
| TICKET-128| **Noyau : `axiom.minimal_chat` et `turn_pipeline` codés en dur dans `loader.py` (~30 occurrences)** — contraire à D2 | ✅ résolu (2026-12-24 : `[ordering] fallback_for`) |
| TICKET-129| **Regenerate : mode de jeu perdu (toujours `"Normal"`) + état « après le tour » injecté dans la variante** (`axiom/regenerate.py`) | ✅ résolu (2026-12-24 : `TurnContext.state_turn_id` / `is_regeneration` ; inventaire et mémoires lus au tour précédent) |
| TICKET-130| **Inventaire : événements écrits même quand l'application échoue ; validations multiples du même objet dans un tour** (`mods/axiom.inventory/main.py`) | ✅ résolu (Lot 16) |
| TICKET-131| **Rewind/fork des croyances : le texte d'une croyance modifiée après N n'est pas restauré** (`observations.py:rollback_observations`) | ✅ résolu (Lots 16 & 18 : texte restauré avec `stale=0`, soft-delete `stale=2` réversible) |
| TICKET-132| **Politique de stockage `events` (réducteurs, DOC §10.2) acceptée par le manifeste mais non implémentée** | ✅ résolu (2026-12-24 : `ctx.journal` : événements typés et réducteurs, `axiom/kernel/journal.py`) |
| TICKET-133| **Hooks hors tour (`on_state_edited`, `on_narrative_edited`, DOC §6.1) inexistants** | ✅ résolu (2026-12-24 : hooks `axiom.session:on_narrative_edited` et `on_state_edited`, `axiom/edits.py`) |
| TICKET-134| **Activation à chaud (D-5) absente : seul le retrait est à chaud** (`loader.py`, `/api/mods/toggle`) | ✅ résolu (2026-12-24 : `enable_mod_hot`, Web et Qt) |
| TICKET-135| **Web : `/api/mods/toggle` et mutations mémoire non protégés contre un tour en cours** (`main_web.py`) | ✅ résolu (Lots 16 & 20 : 409 `TURN_BUSY` + `ACTIVE_SESSION_LOCK` sur toggle, memory, canonize, inventory/move, memory/extract, mods/action, start) |
| TICKET-136| **Noyau : DDL et `ensure_*` des tables de mods encore dans `axiom/schema.py` et `storage_registry.py`** (M1 « étanchéité totale » surestimé) | ✅ résolu (2026-12-24 : `create = "tables:…"` dans `[storage]`, chaque mod crée ses tables) |
| TICKET-137| **Petits écarts : `temperature == 0.7` écrasée dans `resolve_tick` / `UniversalClient` / `ArbitratorEngine` ; docstring `rollback_inventory`** | ✅ résolu (Lots 16 & 18 : `resolve_tick`, `UniversalClient._get_payload` et `ArbitratorEngine.process_turn` préservent `0.7` explicite) |
| TICKET-138| **Tests : un faux mod `axiom.minimal_chat` écrit par `test_lot2_k2` reste résolu par l'importeur du noyau pour les tests suivants** (dépendance d'ordre) | ✅ résolu (2026-12-24 : `conftest.py` rend le jeu de mods, les données déclarées et les clés partagées après chaque test ; 3 ordres tirés au sort passent) |
| TICKET-139| **Crashs critiques prod : `llm_creator.generate_mod` (JSON déplacé dans `tool_call`), mort Hardcore Qt (`_vector_worker`), Claude Qt Test/Browse (`claude_api_key`)** | ✅ résolu (Lot 17) |
| TICKET-140| **Fuite massive de descripteurs de fichiers ChromaDB (`RagService._instances` → `Errno 24` à 93 % du lot principal sous `ulimit -n 1024`)** | ✅ résolu (Lot 17 : `VectorMemory.close()`, LRU 16 + éviction `RagService`, cleanup `conftest.py`) |
| TICKET-141| **Intégrité persistance : perte WAL (`pack_save`/`fork`/`duplicate`/`canonize`), fuite `_pending` living au rewind, entités `runtime` dans `pack_universe`, `Session.fork`+`load`, `State_Cache`, `compile.py`, `regenerate.py`** | ✅ résolu (Lot 18) |
| TICKET-142| **Inventaire : `_subtree_height`/éditeur sans garde anti-cycle, `remove` ignore les conteneurs, `fork_item_instances` crash FK sur objet émergent supprimé** | ✅ résolu (Lot 18) |
| TICKET-143| **Noyau/Patcher/Résolveur/Store : `PUBLIC_SLOTS` (`axiom.help_system:contributions`), faute patch hors gel & `STATE_NEXT_LAUNCH`, conflits résolveur, `cancel_next_launch`, `_can_cascade_hot`, `[storage]` désactivé, `MOD.TOML`/`mods update`, `custom_rules` isolation, `timekeeper` cancel, `illustrations` race** | ✅ résolu (Lot 19) |
| TICKET-144| **Web/Qt/Golden : confinement Web (`/import`, `/import-st`, `/unpack`, `/store`, `allow_bundled`), concurrence/`TURN_CANCEL`/409, `.tab-btn` SPA, `help_system` tooltips/retranslate, `ModsDialog` safe-mode, `TabletopView` rewind 0/regen Companion, angles morts `golden_harness`** | ✅ résolu (Lot 20) |
| TICKET-145| **Noyau : la décision du Héros (mode Companion) reste dans `Session._get_hero_decision` et `axiom.prompts`** (D1) | ✅ résolu (2026-12-24 : mod `axiom.companion`, hook `axiom.kernel:collect_intents`) |
| TICKET-146| **Docs API : `docs/api/runtime.md` et `memory.md` documentent des modules qui ne sont plus dans `axiom/`** (`chronicler`, `time_system`, `modifiers`, `facts`…) | ✅ résolu (2026-12-24 : pages nettoyées, renvoi vers les mods) |
| TICKET-147| **Rechargement d'un mod : les patches d'autres mods sur ses fonctions non `@patchable` sont perdus, mais restent affichés actifs** (`reload_mod_instance`) | ✅ résolu (2026-12-24 : `reinstall_patches` après rechargement ; fonction disparue = panne signalée) |
| TICKET-148| **Régénération : une réponse 100 % JSON donne une variante vide et active ; une accolade JSON dans la prose coupe la fin du texte enregistré** (`strip_json_block`) | ✅ résolu (2026-12-24 : seuls les blocs JSON sont retirés, la prose avec accolades reste ; variante vide refusée) |
| TICKET-149| **Deux pipelines de tour actifs jouent tous les deux le même tour** (`execute_step` appelle tous les mods, le dernier gagne) | ✅ résolu (2026-12-24 : `invoke_last_hook_unguarded` : un seul pipeline joue) |

### TICKET-088 — `fork_save` ne copie pas la mémoire living ni les snapshots

**Découvert le 2026-06-21** (QA fs, même classe que TICKET-086). `axiom/saves.py::fork_save` copie
Saves/Event_Log/Active_Modifiers/Fired_Scheduled_Events/Items_Inventory/Timeline, et reconstruit le
State_Cache. Il **ne copie pas** : `Facts`, `Observations`, `Mental_Models` (mémoire mode living),
ni `Snapshots`/`Modifier_Snapshots` (snapshots de rewind). Forker une save **embarquée** (via
`duplicate_save` legacy) perd donc les faits/croyances/modèles mentaux accumulés et empêche un rewind
correct dans la copie.

**Portée.** `fork_save` ne sert qu'aux saves embarquées legacy (les saves séparées sont copiées
fichier→fichier et gardent tout). Impact réel : legacy + living + duplication.

**Piste.** Étendre `fork_save` aux tables manquantes (en gérant leur création paresseuse : `Facts`/
`Observations`/`Mental_Models` peuvent être absentes d'une vieille base), ou documenter la limite.

**MAJ 2026-09-22 (TICKET-095).** Le fork prend désormais l'inventaire **au tour du fork** (via
`Inventory_Snapshots`) et copie ces snapshots, avec remappage cohérent des `instance_id` (le contenu
des sacs pointait avant vers des ids de la save source). Restent non copiés : Facts/Observations/
Mental_Models, `Snapshots`, `Modifier_Snapshots`.

**Priorité :** basse-moyenne.

---

### TICKET-089 — `package._RUNTIME_TABLES` omet les tables living

**Découvert le 2026-06-21** (QA fs). `axiom/package.py::_runtime_free_cache_copy` purge les tables
runtime du cache embarqué dans un `.axiom` (« définition seule ») via `_RUNTIME_TABLES`. Cette liste
n'inclut **pas** `Facts`/`Observations`/`Mental_Models`. Si une save embarquée legacy a joué en mode
living, sa mémoire (potentiellement du contenu de partie) pourrait voyager dans une archive censée ne
porter que la définition.

**Piste.** Ajouter les trois tables à `_RUNTIME_TABLES` (purge conditionnelle : déjà gardée par
`SELECT 1 FROM sqlite_master`).

**Priorité :** basse — fuite de données de partie dans un export de définition (cas legacy + living).

**Extension (2026-09-26, arbitrage mods, rang 23).** La liste oublie aussi **`Item_Instances`** et
**`Session_Lore`** (`axiom/package.py:94-105`). La purge tourne sous `PRAGMA foreign_keys=OFF`
(`package.py:123`) : pas de cascade depuis `Saves`, ces lignes restent dans l'archive. À traiter avec
088 ; la vraie correction est le registre unique des données de save (`Mods/DOC.md` §13 phase 0c).

---

### TICKET-090 — `paths` : `UNIVERSES_DIR` figé → `get_universes_dir()` ajouté

**Statut (2026-12-05) :** ✅ **Résolu pour le cœur, le CLI et le Web.** `axiom/paths.py` expose désormais `get_universes_dir()` (sensible à `AXIOM_DATA_DIR` et `paths.configure(data_dir=)`), utilisé dans `axiom/cli/play.py`, `axiom/library.py` et `main_web.py`, tandis que `UNIVERSES_DIR` est conservé comme alias de compatibilité (redirigé par `tests/conftest.py`).

---

### TICKET-100 — Rewind web/CLI : ChromaDB jamais rembobinée, doublons au rejeu

**Découvert le 2026-09-23** (critique mods §3.4, confirmé arbitrage rang 3). `Session.rewind`
(`axiom/session.py:408-437`) n'appelle jamais `VectorMemory.rollback` (`axiom/memory.py:482-501`) ;
le docstring de `CheckpointManager.rewind` laisse ça « au caller » (`checkpoint.py:62-63`) et aucun
caller web/CLI ne le fait (`main_web.py:1815`, `main_web.py:1930` — édition de message —,
`axiom/cli/play.py:185`). Seul le chemin Qt le fait (`ui/tabletop_view.py:1012-1023`, avec backup
auto via `workers/db_tasks.py:151-178`).
**Aggravant :** `embed_chunk` identifie chaque chunk par un `uuid4` (`axiom/memory.py:238`) → rejouer
un tour **ajoute** un second chunk au lieu de remplacer ; le RAG voit le futur annulé **et** le nouveau.

**Piste.** `Session.rewind` appelle `VectorMemory.rollback` (et idéalement le backup auto) → le chemin
Qt n'a plus à le faire lui-même (un seul rewind). Ids de chunks déterministes (ex. `save:turn:idx`)
pour que le rejeu écrase. Préfigure le point d'entrée unique de `Mods/DOC.md` §13 phase 0c.
**Priorité :** haute — touche tous les joueurs web/CLI aujourd'hui.

---

### TICKET-101 — Tour échoué ou annulé : `user_input` orphelin + `turn_id` décalé

**Découvert le 2026-09-23** (critique §3.2), **reproduit en exécution** par l'arbitrage (rang 6) avec un
faux LLM levant `LLMConnectionError` : après l'échec, `turn_id == 1`, l'`Event_Log` contient
`(1, 'user_input')` sans narration, `_load_history()` renvoie le message joueur seul.
**Cause :** `self._turn_id += 1` **avant** `process_turn` (`axiom/session.py:209`) ; l'intent est
commité avant l'appel LLM (`axiom/arbitrator.py:230-236`) ; l'intent pool est vidé (`session.py:212-213`).
Même chemin pour `GenerationCancelled` (bouton stop). Au tour suivant, deux messages joueur d'affilée
partent au LLM. Touche Qt, web et CLI (tous passent par `Session`).

**Piste.** En cas d'échec/annulation : restaurer `_turn_id`, supprimer les events du tour avorté (ou
ne les commiter qu'après le LLM, via le tampon `_pending_events` déjà présent), remettre l'intent dans
le pool. Préfigure le tour transactionnel (`Mods/DOC.md` phase 0d).
**Priorité :** haute.

---

### TICKET-102 — Job mémoire living web sans verrou (course avec le rewind)

**Découvert le 2026-09-23** (critique §3.9, arbitrage rang 16 : **probable**, non reproduit — course).
Le job living web est un `threading.Thread` daemon (`main_web.py:2751`) qui lit `turn`, appelle le LLM
(plusieurs secondes) puis écrit Facts/Observations **sans `ACTIVE_SESSION_LOCK`**
(`main_web.py:2685-2745`). Un rewind pendant ce délai laisse des faits pour des tours annulés, puis des
doublons au rejeu. (Sans rapport avec TICKET-083, contrairement à ce que disait la critique.)

**Piste.** « Époque » de session : le job capture un compteur incrémenté à chaque rewind/fork/
chargement et **refuse d'écrire** s'il a changé (`Mods/DOC.md` §10.4). Vérifier aussi le chemin Qt
(`workers/fact_worker.py`).
**Priorité :** moyenne.

---

### TICKET-103 — `fork_save --turn` copie des données postérieures au point de fork

**Découvert le 2026-09-23** (critique §3.6, confirmé arbitrage rang 21). `axiom/saves.py:947-957`
copie tous les `Fired_Scheduled_Events` sans filtrer `fired_turn_id <= turn_id` (la colonne existe
pour ça, TICKET-075 ; le rewind filtre bien, `checkpoint.py:148-151`). Même défaut pour
`Session_Lore` (copie sans filtre sur `origin_turn`, `saves.py:920-930`). Accessible via
`axiom saves fork --turn N` (`axiom/cli/saves_cmd.py:234`) ; `duplicate_save` forke sans point, pas
d'effet. (Les modifiers copiés « as-is » sont un choix documenté, `saves.py:856`, rattaché à 088.)

**Piste.** Ajouter les deux filtres. **Priorité :** basse.

---

### TICKET-104 — `regenerate.py` : remplacement de consigne sans effet

**Découvert le 2026-09-23** (critique §3.11), **reproduit** par l'arbitrage (rang 22) :
`build_narrative_prompt` ne contient pas la chaîne `"You MUST end your response with a JSON block"`
(la consigne réelle est le bloc `~~~json`, `axiom/prompts.py:57`) → le `.replace` de
`axiom/regenerate.py:73-79` ne fait rien. Le texte régénéré, **JSON compris**, est stocké tel quel
(`regenerate.py:103`) ; masqué à l'affichage (Qt `ui/widgets/chat_display.py:84`, web
`web/app.js:1516`) mais **renvoyé au LLM** dans l'historique (`regenerate.py:36`, `Session._load_history`).
Note : la régénération se fait aussi sans stats, RAG ni lore (`regenerate.py:60-70`).

**Piste.** Cibler la vraie consigne (ou construire le prompt sans le bloc JSON) et retirer tout bloc
JSON du texte avant `append_variant`. **Priorité :** basse-moyenne.

---

### TICKET-105 — `_pending_correction` non remise à zéro au rewind

**Découvert le 2026-09-23** (critique §3.3, confirmé arbitrage rang 24). L'indice « l'action a échoué »
vit sur `self._pending_correction` (`axiom/arbitrator.py:152,450,465,1731-1734`). Au rewind,
`Session.rewind` appelle `invalidate_stats_cache` (`session.py:415`), qui ne le touche pas
(`arbitrator.py:166-176`) → un indice issu d'un tour annulé peut être injecté une fois.

**Piste.** Remettre à `None` au rewind (et au chargement de save). **Priorité :** basse.

---

### TICKET-106 — Audit et alignement de l'encapsulation / détachement total du noyau sur l'ensemble des autres mods officiels

**Besoin identifié le 2026-09-30** (clarification utilisateur lors du chantier `feature-help-system-mod`) :
Un mod officiel ne doit pas seulement masquer des éléments d'interface via un toggle ou des conditions `if is_mod_enabled(...)` dans le code du noyau.
Le mod doit **contenir** l'intégralité de son code fonctionnel, et sa désactivation doit signifier le **détachement total** du code du noyau (zero overhead, aucun listener ou hook résiduel sur l'application hôte).

**Historique et rectification (2026-10-03) :**
- Marqué « RÉSOLU » le 2026-09-30 à tort : le code avait en fait été rapatrié dans `axiom/` avec de faux shims `importlib`, et le noyau continuait d'exécuter l'inventaire, les modificateurs et le temps en dur.
- **RÉELLEMENT RÉSOLU (Phase 2 vrai déplacement — octobre 2026) :**
  - Code fonctionnel extrait intégralement dans `mods/` (`axiom.illustrations`, `axiom.time`, `core.stat_dynamics`, `axiom.inventory`, `axiom.living_memory`).
  - Zéro import de mod dans le noyau (`axiom/`) : `tests/test_engine_headless.py` vérifié avec 0 violation `check_headless`.
  - Politiques `[storage]` `custom` : gestionnaires `rewind` / `fork` / `snapshot` exécutés depuis `storage.py` pour tout mod installé, même décoché, garantissant l'intégrité des sauvegardes.
  - Décoché = zéro hook, zéro slot, zéro prompt exécuté au tour.
  - `axiom.providers` seule source d'IA (safe mode inclus, message clair sans fallback noyau).
  - Suivi : `maintenance/Mods/phase-2-vrai-deplacement/`.

---

### TICKET-107 — 11 clés de traduction manquantes dans les réglages et éditeurs Qt

**Découvert lors de l'audit réel du 2026-10-03** :
Onze clés appelées par `tr("...")` dans l'interface Qt ne figurent pas dans `core/locales/en.toml` (et sont donc absentes dans l'ensemble des 10 langues gérées). Elles s'affichent brutes ou causent des avertissements.

**Clés identifiées (11, vérifiées dans le code le 2026-10-03) :**
- `mods/axiom.ui.qt/ui/settings_dialog.py` (liste des modèles) — **affichées brutes** : `select_model`,
  `filter_models_placeholder`, `model_list_error`, `unknown_error`.
- Avec un texte de repli en dur dans le code (jamais traduites, avertissement au log) :
  `apply_preset_tooltip` (`widgets/stat_definition_editor.py`), `select_stats` (`widgets/entity_editor.py`),
  `dice_box_title` (`widgets/dice_box.py`), `importing_st` / `importing_universe` (`hub_view.py`),
  `question` (`widgets/story_setup_editor.py`), `quantity` (`mods/axiom.inventory/ui/inventory_view.py`).
- Plusieurs manquaient déjà sur `main` (hors chantier mods).

**Action requise :**
Ajouter ces 11 clés avec leurs textes de référence dans `core/locales/en.toml`, puis propager dans les 9 autres langues (`fr.toml`, `de.toml`, `es.toml`, etc.).
**Priorité :** moyenne (qualité visuelle et i18n de l'application Qt).

---

### TICKET-108 — Robustesse des petits modèles (Stheno 8B / Gemma 4B / KoboldCPP) : usurpation joueur, fuite lore, RAG & samplers (✅ Résolu 2026-10-17)

**Constat et contexte (remontée utilisateur 2026-10-04) :**
Sur des modèles compacts (ex: `Gemma-4-E4B-Uncensored-HauhauCS-Aggressive-Q5_K_P.gguf` exécuté sous KoboldCPP) avec des univers riches en lore et complexité narrative :
1. **Dernier message du joueur souvent ignoré ou écrasé :**
   - Dans `axiom/prompts.py:807-834`, un message `role: "system"` (`final_instr` : rappels de verbosité, consignes de focalisation) est injecté *après* le message `role: "user"`.
   - Les chat-templates des petits LLMs et des backends comme KoboldCPP gèrent mal les rôles système placés après l'utilisateur. Le modèle subit un effet de récence disproportionné (l'attention se concentre sur les derniers tokens de consignes de sortie et « écrase » l'action du joueur juste avant).
   - De plus, en mode solo, l'enveloppe technique `[SIMULTANEOUS ACTIONS FOR THIS TICK]\n[player] INTENT: ...` dilue l'action dans du métalangage inutile.
2. **Fuite des secrets, mystères et identités cachées (omniscience naïve des petits modèles) :**
   - Lorsqu'une information confidentielle (ex: identité secrète d'un PNJ, complot, vérité cachée) est inscrite dans le `global_lore` ou le `lore_book`, les petits modèles (qui ont une Théorie de l'Esprit limitée) considèrent naïvement que tous les personnages de la scène la connaissent et la divulguent spontanément.
   - Les règles actuelles (`axiom/prompts.py:712-726`) n'imposent aucune barrière épistémique sur les connaissances des PNJ.

**Objectif & Approche architecturale (Directives claires) :**
- **Refus des rustines spécifiques au cas par cas :** Ne PAS alourdir le prompt système avec des règles séparées pour les « identités secrètes », puis pour les « mystères », puis pour les « complots » (ce qui saturerait la fenêtre d'attention des modèles 4B et augmenterait le coût en tokens).
- **Règle universelle et concise :** Formuler **une seule phrase ou directive forte** dans les `NARRATOR RULES` (ou le cadre de narration) couvrant l'asymétrie d'information de manière générale et universelle.
  - *Exemple de principe :* Les PNJ n'agissent et ne s'expriment qu'en fonction de ce qu'ils ont personnellement perçu ou appris directement en jeu ; toute information de fond (secrets, identités cachées, mystères, mobiles dissimulés) reste strictement inconnue d'eux tant qu'elle n'est pas expressément découverte ou révélée dans la scène.
- **Assainissement de la fin de prompt :**
  - Fusionner les rappels finaux de verbosité soit dans le message système initial, soit à la fin du message utilisateur, évitant ainsi le rôle `system` traînant après le `user`.
  - Alléger le gabarit `[SIMULTANEOUS ACTIONS FOR THIS TICK]` en mode solo.

**Priorité :** moyenne (qualité d'expérience majeure pour les modèles légers locaux).

---

### TICKET-109 — Samplers DRY, initiative physique PNJ & formatage roman (Stheno v3.4 / KoboldCPP) (✅ Résolu 2026-10-17)

**Constat (session test 11 tours Stheno v3.4 / KoboldCPP) :**
Après la résolution de l'usurpation d'agence par le TICKET-108, quatre nouveaux symptômes sont apparus à partir du Tour 6 :
1. *Effondrement stylistique (boucles de phrases)* : répétition mot pour mot d'expressions ("eyes widen", "flicker of something darker", "edges of her cloak") due à une température trop basse (0.7) et à l'absence de sampler DRY (*Don't Repeat Yourself*).
2. *Paralysie d'initiative PNJ & baiser bloqué* : la formulation précédente de la consigne d'agence ("NEVER describe what 'You' do, say, or think") empêchait les PNJ d'interagir physiquement avec le joueur (ex. baiser ou contact physique) ou de prononcer un vœu ordonné par le joueur.
3. *Perte des guillemets doubles sur les dialogues* : la règle "Formatting: Use *actions* and \"dialogue\"" provoquait la disparition des guillemets doubles par confusion avec les astérisques de narration.
4. *Coupure de phrases* : headroom de tokens insuffisant sur réponses longues.

**Résolution :**
- **Samplers DRY & température 1.12** : intégration dans `AppConfig` et `UniversalClient` des paramètres KoboldCPP (`dry_multiplier=0.8`, `dry_base=1.75`, `dry_allowed_length=2`, `dry_sequence_breakers=["\n", ":", "\"", "*"]`, `trim_stop=True`) et température par défaut à 1.12 pour `universal`/`ollama`.
- **Initiative physique PNJ** : déblocage explicite dans `axiom/prompts.py` (les PNJ accomplissent les actions physiques demandées par le joueur), en bornant l'interdiction à la non-invention de dialogues ou décisions internes pour le joueur.
- **Format roman standard** : narration en texte brut (sans astérisques), dialogues strictement entre guillemets doubles `"..."`.
- **Macro `{{user}}` / `<user>` préservée à l'import ST** : résolution au runtime dans `prompts.py` plutôt qu'en dur à l'import.
- **Headroom tokens** : `verbosity_to_tokens` relevé (short=300, balanced=600, talkative=1200).
- Suivi : `maintenance/tickets/TICKET-109-samplers-dry-initiative-pnj/`.
**Statut :** ✅ résolu.

---

### TICKET-127 — Export d'univers `.axiom` sans modpack recommandé/requis (`axiom/package.py`)

**Constat (audit d'octobre 2026) :**
Alors que les sauvegardes (`.axiomsave`) incluent désormais un manifeste d'intégrité `modpack.json` avec les hash SHA-256 et avertissent à l'ouverture en cas de divergence, l'export/import d'univers `.axiom` (`axiom/package.py`) ne sérialise aucun modpack recommandé ou requis dans l'archive.
Un univers conçu pour fonctionner avec des mods de mécanique (ex: `axiom.inventory`, `community.survival`, ou des mods tiers) peut être importé et joué sur une instance où ces mods sont absents ou désactivés, sans avertissement.

**Piste :**
Inclure un fichier optionnel ou une section `[modpack]` dans `universe.toml` / l'archive `.axiom`, et vérifier lors de la sélection ou de la création de partie la présence des mods requis.
**Priorité :** basse-moyenne.

---

### TICKET-110 — `axiom.minimal_chat` : violation d'encapsulation via accès à `mod_ctx._registry`

**Constat (audit d'octobre 2026) :**
Dans `mods/axiom.minimal_chat/main.py:23`, la résolution du LLM backend effectuait :
```python
registry = getattr(mod_ctx, "registry", None) or getattr(mod_ctx, "_registry", None)
```
`ModContext` ne possède pas d'attribut public `registry`, et l'accès à son attribut privé `_registry` violait la règle d'encapsulation et le principe selon lequel les mods officiels doivent consommer la même API publique que les mods tiers (Règle D2).

**Résolution (2026-10-04) :**
`resolve_llm_backend(registry=mod_ctx)` est désormais appelé directement. `ModContext` implémente publiquement `get_slot` et `get_service`, ce qui satisfait l'interface attendue sans aucun accès à l'attribut privé. Validé par `tests/test_minimal_chat_mod.py`.
**Statut :** ✅ résolu.

---

### TICKET-111 — Noyau neutre (K12) : résidus JDR et imports LLM dans `axiom/kernel/`

**Constat (audit d'octobre 2026) :**
Malgré la réussite du déplacement de Phase 2 (zéro import `mods.` dans `axiom/`), le noyau (`axiom/kernel/`) n'est pas encore 100% neutre :
1. `axiom/kernel/registry.py:23` importe `GenerationCancelled` depuis `axiom.backends.base` (un concept propre aux LLM) pour le propager hors des hooks.
2. `axiom/kernel/context.py:15` importe `AppConfig` depuis `axiom.config` (qui porte des clés d'API LLM et réglages JDR).
3. `axiom/kernel/step_context.py:18` (`KernelStepContext`) possède des champs hardcodés spécifiques au JDR narratif (`llm`, `time_llm`, `vector_memory`, `hero_entity_id`, `intents`).
4. `axiom/kernel/llm_creator.py` est toujours situé dans `axiom/kernel/` au lieu d'un mod dédié (`axiom.creator_studio` ou `axiom.mod_creator`).

**Piste :**
- Définir une exception générique de cancellation dans le noyau (ex: `StepCancelled`) et la faire hériter ou mapper.
- Passer un dictionnaire ou une interface de configuration abstraite au `ModContext`.
- Rendre `KernelStepContext` purement agnostique (stocker les données métier dans `payload` ou `extras`).
- Déplacer `llm_creator.py` dans un mod (TICKET-C4).
**Priorité :** moyenne (achèvement de la vision du noyau neutre K12).

---

### TICKET-112 — Harnais Golden : `_canonical_tables` omet les tables déclarées par les mods si appelé isolément (`golden_harness.py:422`)

**Constat (audit d'octobre 2026) :**
Dans `axiom/testing/golden_harness.py:422`, la liste des tables à canonicaliser filtrait `CORE_STORAGE_REGISTRY` directement. Si `canonicalize_save` ou `compare_saves` était exécuté dans un processus de test sans qu'une fonction comme `get_runtime_tables()` ou un bootstrap de modpack n'ait été appelé au préalable, `_ensure_mod_storage()` n'avait pas tourné et les tables déclarées par les mods (`Facts`, `Observations`, `Item_Instances`, etc.) étaient omises.

**Résolution (2026-10-04) :**
Ajout d'un appel explicite à `_ensure_mod_storage()` au début de `_canonical_tables` dans `golden_harness.py`. Validé par `tests/test_golden_step.py`.
**Statut :** ✅ résolu.

---

### TICKET-113 — Manifeste de mod : section déclarative `[schema]` du `mod.toml` ignorée au parsing (`manifest.py`)

**Constat (audit d'octobre 2026) :**
Bien que les migrations de base de données dynamiques fonctionnent via `ctx.register_migrations(...)` et soient appliquées à la création/ouverture de save, le parseur de manifeste `axiom/kernel/manifest.py` ne lit ni ne valide la table déclarative `[schema]` éventuellement spécifiée dans `mod.toml` (contrairement à `[storage]`).

**Piste :**
Ajouter `_parse_schema_section(data.get("schema", {}))` dans `axiom/kernel/manifest.py` et mapper les migrations de versions déclaratives vers le gestionnaire de migrations.
**Priorité :** basse.

---

### TICKET-114 — Harnais Golden : omission des tables de stockage `custom` (`Observations`, `Mental_Models`, `Item_Instances`, `Active_Modifiers`)

**Constat (audit d'octobre 2026) :**
Dans `axiom/testing/golden_harness.py:428-430`, `_canonical_tables` filtre :
```python
specs = [
    s for s in CORE_STORAGE_REGISTRY
    if s.is_runtime and s.save_scoped and not s.external and s.columns
    and s.table_name != "Event_Log"
]
```
Or, toutes les tables enregistrées via `declare_mod_storage` sous la politique `StoragePolicy.CUSTOM` (`Observations`, `Mental_Models` pour `axiom.living_memory` ; `Item_Instances`, `Items_Inventory` pour `axiom.inventory` ; `Active_Modifiers` pour `core.stat_dynamics`) n'ont pas de champ `columns` défini (`columns is None`).
Par conséquent, `s.columns` est falsy et ces tables sont **systématiquement et totalement omises** de la canonicalisation du Golden Harness. Le test golden step ne vérifie donc ni les croyances et modèles mentaux de la mémoire vivante, ni les objets de l'inventaire, ni les modificateurs de statistiques, contredisant l'affirmation de « vérification complète » dans `TODO.md` (0a).

**Piste :**
Pour les tables `custom` ayant une table SQL associée (`save_scoped and not external`), inspecter dynamiquement les colonnes de la table via `PRAGMA table_info` ou définir `columns` dans la déclaration de stockage, afin que le Golden Harness compare réellement l'intégralité de l'état runtime.
**Résolution (2026-10-14) :**
Dans `axiom/testing/golden_harness.py:428-445`, la condition de filtrage a été allégée pour inclure toutes les tables `is_runtime and save_scoped and not external`. Pour les tables sans `spec.columns` explicite, les colonnes disponibles de la table sont lues dynamiquement via `PRAGMA table_info`. Toutes les tables (`Observations`, `Mental_Models`, `Item_Instances`, `Items_Inventory`, `Active_Modifiers`) sont désormais canonicalisées et comparées. Validé par `tests/test_golden_step.py`.
**Statut :** ✅ résolu.

---

### TICKET-115 — `Mod_KV` : crash `UNIQUE constraint failed` sur réinsertion après delete + écritures anti-chronologiques permises

**Constat (audit d'octobre 2026) :**
Dans `axiom/kernel/kv_store.py:46-85`, `_kv_write` recherche la ligne active avec :
```python
active = conn.execute(
    "SELECT from_step FROM Mod_KV "
    "WHERE save_id = ? AND mod_id = ? AND key = ? AND to_step IS NULL;",
    (save_id, mod_id, key),
).fetchone()
```
1. **Crash `UNIQUE constraint failed` :** Si une clé a été supprimée au tour N (ce qui positionne `to_step = N`), `active` devient `None`. Si le mod tente ultérieurement d'écrire une valeur pour cette clé au même step N, le code tente un `INSERT INTO Mod_KV ... VALUES (..., from_step=N, to_step=NULL)`. Comme la clé primaire est `(save_id, mod_id, key, from_step)`, SQLite lève immédiatement `sqlite3.IntegrityError: UNIQUE constraint failed`.
2. **Écritures dans le passé non détectées après suppression :** La vérification `if active is not None and step < active[0]` ne s'applique que si `active` n'est pas None. Si une clé a été supprimée au tour 3, une écriture ultérieure au tour 1 est acceptée sans erreur, insérant `(from_step=1, to_step=NULL)` qui chevauche l'intervalle historique `(from_step=2, to_step=3)`.

**Piste :**
Rechercher le dernier `from_step` existant (actif ou historique : `SELECT MAX(from_step), to_step FROM Mod_KV WHERE save_id = ? AND mod_id = ? AND key = ?`). Vérifier que `step >= max_from_step` et traiter correctement la réactivation/mise à jour sur le même step.
**Résolution (2026-10-14) :**
Dans `axiom/kernel/kv_store.py:45-89`, `_kv_write` vérifie désormais la frontière temporelle maximale `max(from_step, to_step)` sur l'historique complet pour interdire formellement toute écriture anti-chronologique, même après suppression. Si une ligne existe déjà pour le step courant (active ou clôturée par une suppression antérieure au même tour), elle est mise à jour avec `to_step = NULL` évitant le conflit d'unicité. Validé par sondes unitaires et `tests/test_turn_pipeline_b2.py`.
**Statut :** ✅ résolu.

---

### TICKET-116 — Tabletop Qt : désynchronisation de l'UI (`_turn_id` incrémenté, historique et chat pollués) en cas de tour échoué

**Constat (audit d'octobre 2026) :**
Dans `mods/axiom.ui.qt/ui/tabletop_view.py:760-770`, lors de la soumission d'une action joueur :
```python
self._turn_id += 1
self._turn_label.setText(tr("turn_fmt", count=self._turn_id))
self._chat.append_user_message(text, turn_id=self._turn_id)
self._history.append({"turn_id": self._turn_id, "event_type": "user_input", "payload": text})
```
L'état local de l'UI Qt est avancé *avant* l'exécution du tour en arrière-plan.
En cas d'échec du worker (`_on_worker_error` l.1329), la transaction SQL est annulée dans la base de données, mais côté Qt :
- `self._turn_id` n'est jamais décrémenté.
- `_turn_label` n'est pas restauré.
- Le message utilisateur reste dans `self._chat`.
- L'entrée `user_input` orpheline reste dans `self._history`.
À la tentative suivante, `self._turn_id` est de nouveau incrémenté (+2 au total) et deux entrées utilisateur consécutives polluent l'historique UI. Il s'agit du bug exact de TICKET-101 non résolu sur la couche Tabletop Qt.

**Piste :**
Dans `_on_worker_error`, restaurer `self._turn_id -= 1`, retirer la dernière entrée de `self._history` et de `self._chat`, et rafraîchir `_turn_label`.
**Résolution (2026-10-14) :**
Dans `mods/axiom.ui.qt/ui/tabletop_view.py:1335-1345`, `_on_worker_error` retire l'entrée orpheline de `self._history`, décrémente `self._turn_id`, met à jour `_turn_label` et reconstruit l'affichage via `self._chat.rebuild_from_history()`. Validé par `tests/test_turn_pipeline_b2.py::test_qt_worker_shows_llm_unreachable_message`.
**Statut :** ✅ résolu.

---

### TICKET-117 — Tabletop Qt : import inconditionnel de `axiom.help_system` provoquant un crash si le mod est désinstallé

**Constat (audit d'octobre 2026) :**
Dans `mods/axiom.ui.qt/ui/main_window.py:94` :
```python
from mods.axiom.help_system.ui.help_system import install_tooltip_gate
install_tooltip_gate(QApplication.instance())
```
Cet import est inconditionnel et direct. Pourtant, `mods/axiom.ui.qt/mod.toml` déclare explicitement :
`"axiom.help_system" = { version = ">=1.0.0", optional = true }`.
Si le mod `axiom.help_system` n'est pas installé sur la machine ou a été supprimé des dossiers de mods, `MainWindow.__init__` lève un `ModuleNotFoundError` fatal et l'application Qt ne peut pas démarrer.

**Piste :**
Entourer l'import et l'installation du tooltip gate d'un `try/except (ImportError, ModuleNotFoundError)` ou vérifier la présence du service/mod via le registre du noyau avant d'installer la porte de tooltip.
**Résolution (2026-10-14) :**
Dans `mods/axiom.ui.qt/ui/main_window.py:92-98`, l'import et l'appel à `install_tooltip_gate` sont entourés d'un bloc `try/except (ImportError, ModuleNotFoundError)` empêchant tout crash au démarrage si le mod d'aide n'est pas présent.
**Statut :** ✅ résolu.

---

### TICKET-118 — `axiom.minimal_chat` : absence de bascule automatique lors de la désactivation de `axiom.world`

**Constat (audit d'octobre 2026) :**
`mods/axiom.minimal_chat/mod.toml` est configuré avec `enabled_by_default = false`.
Si un utilisateur désactive `axiom.world` dans ses réglages :
1. `axiom.turn` est rejeté par le résolveur car sa dépendance requise `axiom.world` est inactive.
2. `turn_pipeline` n'a plus aucun fournisseur actif (puisque `minimal_chat` est désactivé par défaut).
3. `axiom.ui.qt` est rejeté car sa dépendance `turn_pipeline` est introuvable.
4. L'application Qt/CLI échoue au démarrage avec un message d'erreur bloquant.
Le passage sur `axiom.minimal_chat` ne se produit que si l'utilisateur lance explicitement l'exécutable avec l'argument `--safe-mode`. L'affirmation que « tout décoché » bascule de manière transparente sur le chat minimal en mode normal n'est pas vérifiée.

**Piste :**
Si `axiom.turn` ne peut pas être satisfait mais que l'interface a besoin d'un `turn_pipeline`, le résolveur devrait automatiquement promouvoir un mod de secours compatible fournissant `turn_pipeline` (tel que `axiom.minimal_chat`) ou clarifier l'activation dans l'UI des réglages.
**Résolution (2026-10-14) :**
Dans `axiom/kernel/loader.py:309-335`, `plan_modpack` vérifie si `turn_pipeline` est présent dans le plan d'ordre de chargement. Si absent (ex: `axiom.world` décoché), `axiom.minimal_chat` est automatiquement promu comme repli transparent (sauf si explicitement désactivé par l'utilisateur). `load_mod` supporte `force_enabled=True` pendant le bootstrap pour initialiser le mod promu. Validé par `tests/test_minimal_chat_mod.py`.
**Statut :** ✅ résolu.

---

### TICKET-119 — Noyau : requêtes SQL directes sur la table `Timeline` d'`axiom.time` dans `axiom/saves.py` et `axiom/db_helpers.py`

**Constat (audit d'octobre 2026) :**
Bien que la Phase 2 ait extrait le code des 5 fonctionnalités hors de `axiom/`, `axiom/saves.py` (l.76, 85, 363) et `axiom/db_helpers.py` (l.373) exécutent toujours des requêtes SQL directes sur la table `Timeline` (`SELECT MAX(in_game_time) FROM Timeline`, `INSERT INTO Timeline`, etc.).
Le test de non-régression `test_kernel_holds_no_feature_data_logic` dans `tests/test_engine_headless.py` réussit uniquement parce que `Timeline` a été volontairement omis de son expression régulière de vérification.

**Piste :**
Déléguer la résolution du temps en jeu et l'initialisation de la chronologie aux gestionnaires de stockage déclarés par le mod `axiom.time` via l'interface `[storage]`, sans requête SQL en dur dans le noyau.
**Résolution (2026-10-14) :**
Extraction complète réalisée :
1. Création de `mods/axiom.time/storage.py` implémentant le fournisseur `TimelineStorage` (`get_current_time`, `get_turn_at_minute`, `get_in_game_minutes_at`, `record_initial_time`).
2. Déclaration dans `mods/axiom.time/mod.toml` sous `[storage.timeline]` de `time_provider = "storage:TimelineStorage"`.
3. Support de `time_provider` dans `axiom/kernel/manifest.py`, `axiom/kernel/loader.py` et `axiom/storage_registry.py` (via `TableStorageSpec.time_provider`).
4. Remplacement de toutes les requêtes SQL directes sur `Timeline` dans `axiom/saves.py` (l.76, 85, 363) et `axiom/db_helpers.py` (l.373) par les appels au fournisseur via `axiom.storage_registry`.
5. Ajout de `Timeline` dans l'expression régulière de garde de `test_kernel_holds_no_feature_data_logic` dans `tests/test_engine_headless.py`. 0 violation restante.
**Statut :** ✅ résolu.

---

### TICKET-120 — CLI : absence de gestionnaire de sauvegarde automatique (`set_rewind_backup_handler`) lors du rewind

**Constat (audit d'octobre 2026) :**
Lors d'un rewind via `workers/db_tasks.py` (Qt) ou `main_web.py` (Web), `set_rewind_backup_handler(create_auto_backup)` est configuré, assurant la création d'un point de restauration de secours avant toute modification de la base.
En revanche, les points d'entrée CLI (`axiom/cli/play.py` et `axiom/cli/saves_cmd.py`) n'enregistrent aucun gestionnaire de backup avant d'invoquer `Session.rewind` ou `CheckpointManager.rewind`. Un rewind en CLI s'exécute donc sans filet de sécurité.

**Piste :**
`axiom/cli/` fait partie du package moteur headless `axiom/` vérifié par `export_engine.check_headless` (qui interdit tout import de `database/`, `core/`, `ui/`, `workers/`). Pour disposer de backups automatiques en CLI sans violer la frontière headless, soit déplacer `backup_manager.py` dans le moteur (`axiom/backup.py`) en le rendant agnostique, soit injecter le handler via un lanceur d'application.
**Statut :** ouvert — frontière architecturale headless.

---

### TICKET-121 — UI Web : 100% de code mort dans les routes de mutation de la mémoire vivante (`main_web.py:356-495`)

**Constat (audit d'octobre 2026) :**
Dans `main_web.py:356-408` (`_handle_memory_fact_mutation`), `419-451` (`_handle_memory_belief_mutation`) et `462-494` (`_handle_memory_model_mutation`), les blocs `if action == "create": ...`, `if action == "update": ...` et `if action == "delete": ...` sont tous indentés à l'intérieur du bloc `except ImportError:` après l'instruction `return` :
```python
try:
    from mods.axiom.living_memory.facts import Fact, delete_fact, insert_facts, update_fact
except ImportError:
    self.send_error_json(404, "Living memory mod not loaded")
    return

    if action == "create":  # <-- INDENTÉ DANS LE EXCEPT APRÈS RETURN !
```
Quand le mod `axiom.living_memory` est chargé, l'import réussit, le bloc `except` est sauté, et les méthodes retournent `None` sans rien faire et sans envoyer aucune réponse HTTP. L'édition de la mémoire vivante en Web est 100% inopérante.

**Piste :**
Désindenter le code métier pour qu'il s'exécute normalement après le bloc `try/except ImportError`.
**Priorité :** critique (fonctionnalité web complètement cassée).

---

### TICKET-122 — UI Web : `/api/session/inventory/move` échoue systématiquement en HTTP 400 (`main_web.py:1601` vs `web/app.js:1079`)

**Constat (audit d'octobre 2026) :**
Dans `web/app.js:1078-1081`, le déplacement d'un item envoie :
```javascript
body: JSON.stringify({
  instance_id: n.instance_id,
  dest_holder_kind: parts[0],
  dest_holder_id: parts.slice(1).join(':')
})
```
Or `main_web.py:1601-1604` vérifie :
```python
dest_kind = payload.get("dest_kind")
dest_id = payload.get("dest_id")
if not instance_id or not dest_kind or not dest_id:
    self.send_error_json(400, "Missing required parameters")
```
Les clés ne correspondent pas (`dest_kind` vs `dest_holder_kind`). Tout déplacement d'objet dans l'interface Web est rejeté en erreur 400.

**Piste :**
Accepter `dest_kind or payload.get("dest_holder_kind")` et `dest_id or payload.get("dest_holder_id")` dans `main_web.py`.
**Priorité :** haute (bug UX bloquant).

---

### TICKET-123 — Pipeline du tour : injection des sections de prompt M6 erronée (`mods/axiom.turn/main.py:191-206`)

**Constat (audit d'octobre 2026) :**
1. Pour `pos == "user"` (l.200-201), `messages[-1]["content"] += f"\n\n{text}"` injecte la section dans le dernier message qui est le message `system` `CRITICAL REMINDER` (`axiom/prompts.py:834`), au lieu du message `user` (`messages[-2]`).
2. Pour `pos == "system"`, le texte est concaténé à la fin de `messages[0]["content"]`, après le bloc de schéma `~~~json` final.
3. Les positions `after_lore`, `pre_history`, `post_history` définies par la spécification M6 manquent dans `SECTION_POSITIONS` (l.86) et lèvent `PromptSectionError`.

**Piste :**
Cibler le message d'index -2 pour `user` (ou chercher le dernier message `role == "user"`), insérer les sections `system` avant le bloc JSON, et ajouter les positions manquantes.
**Priorité :** haute (qualité d'assemblage du prompt LLM).

---

### TICKET-124 — UI Qt : widgets des mods ignorés par `continue` dans `settings_dialog.py:312` et `constants_sidebar.py:131`

**Constat (audit d'octobre 2026) :**
Cinq widgets développés dans les mods (`InventoryTreeView`, `TimelineView`, `UniversalLLMSettingsTab`, `CloudSettingsTab`, `ImageSettingsTab`, `MemorySettingsTab`) sont enregistrés dans les slots d'interface Qt `axiom.ui.qt:sidebar_widget` et `axiom.ui.qt:settings_tab`.
Cependant, l'UI Qt filtre explicitement ces identifiants par un `continue` pour conserver ses propres vues codées en dur, laissant le code extrait dans les mods à l'état de code mort.

**Piste :**
Supprimer le contournement ou intégrer harmonieusement les widgets contribués pour honorer l'architecture de slots.
**Priorité :** moyenne.

---

### TICKET-125 — Providers : `ProvidersService` incomplet pour 5 providers cloud (`mods/axiom.providers/main.py:150-156`)

**Constat (audit d'octobre 2026) :**
`ProvidersService` n'enregistre que 3 drivers (`gemini`, `ollama`, `universal`). Pour `claude`, `venice`, `fireworks`, `openai`, `openrouter`, `get_driver()` renvoie `None`, ce qui fait que `test_connection()` renvoie `True` sans rien tester, et `list_models()` renvoie `[]`. De plus, `SettingsDialog` contourne le service et appelle directement `build_llm_from_config`.

**Piste :**
Enregistrer des drivers pour les 5 backends cloud dans `ProvidersService` et router les tests de connexion et listes de modèles via le service.
**Priorité :** moyenne.

---

### TICKET-126 — Paquet PyPI `export_engine.py` inutilisable sans `mods/` (Zip Slip `store.py` corrigé)

**Constat (audit d'octobre 2026, mis à jour le 2026-12-05) :**
1. **Ouvert (S5) :** `export_engine.py` exclut `mods/`, mais `Session.take_turn()`, `resolve_llm_backend()` et `axiom play` exigent respectivement `axiom.turn`/`axiom.minimal_chat`, `axiom.providers` et `axiom.cli`. Un avertissement explicite a été ajouté au README exporté (`export_engine.py`), mais le paquet PyPI standalone ne doit pas être publié tant qu'un repli headless ou un bundle de mods essentiels n'est pas fourni.
2. **✅ Corrigé (Lots 3 & 9) :** La vulnérabilité Zip Slip / Path Traversal dans `axiom/kernel/store.py` est corrigée via `safe_extract_zip` (validation de chaque membre, normalisation `\`, refus des symlinks, staging atomique, et blocage `file://` depuis un index distant).

**Priorité :** haute (viabilité de la distribution PyPI standalone).


---

### TICKET-128 — Noyau : `axiom.minimal_chat` et `turn_pipeline` codés en dur dans `axiom/kernel/loader.py`

**Constat (audit 2026-12-18, vérifié dans le code) :** `loader.py` contient ~30 occurrences de
`"axiom.minimal_chat"` (l.367-378, 845, 883-914, 932-985, 1177-1195) et de l'id virtuel
`"turn_pipeline"` (l.358-365, 839-878). C'est exactement le symptôme interdit par **D2**
(« le noyau contient `if mod_id == "axiom-turn"` »). La promotion de repli (K2 / TICKET-118) est
marquée ✔ dans `ETAT_REEL.md` sans entrée au registre des décisions (§14). Même logique côté Qt :
`settings_dialog.py` saute en dur les onglets `universal_llm`, `cloud_llm`, `illustrations`,
`living_memory` des mods officiels (cf. TICKET-124).
**Piste :** soit tracer l'exception en §14 (décision utilisateur), soit la rendre générique
(ex. un champ de manifeste `fallback_for = "turn_pipeline"` lu par le chargeur).
**Priorité :** moyenne (architecture, pas de bug joueur).

---

### TICKET-129 — Regenerate : mode de jeu perdu + état « après le tour » injecté (`axiom/regenerate.py`)

**🔄 Lot 16 (2026-12-18) :** pt 1 corrigé (`mode=` transmis par `Session`, sinon lu dans `Saves.difficulty`). Pt 3 **non changé, volontairement** : le DOC §6.1 veut qu'un mod dont une contribution lève soit désactivé et signalé, et `test_lot2_regenerate_user_target_isolation_and_context` le vérifie. Pour les mods tiers, la bonne correction serait de donner à `_RegenCtx` tous les attributs d'un `TurnContext`. **Reste pt 2.**

**Constat (audit 2026-12-18) :**
1. `regenerate_variant` n'a pas de paramètre `mode` et n'en passe pas à `build_narrative_prompt`
   (défaut `"Normal"`) ; `_RegenCtx.mode = "Normal"` en dur. Une variante d'un tour Companion,
   Hardcore ou Multiplayer (narration à la 3ᵉ personne) est générée avec le prompt Normal.
2. Les sections de prompt des mods sont construites sur l'état **actuel** de la save, donc après le
   tour régénéré : l'inventaire (`build_inventory_prompt_section`) et les faits/croyances
   (`recall_lines`) contiennent déjà les effets du tour qu'on régénère.
3. Latent : `_RegenCtx` n'a qu'une partie des attributs d'un `TurnContext` ; un mod tiers qui lit
   un attribut absent lève `AttributeError` → `report_fault` → **mod désactivé pour tout le processus**
   juste parce que l'utilisateur a cliqué « régénérer ». Les mods officiels utilisent `getattr`.
**Piste :** passer `session._mode` ; borner les sections au tour N-1 (ou les désactiver en regenerate) ;
ne pas désactiver un mod pour une erreur levée hors tour.
**Priorité :** moyenne.

---

### TICKET-130 — Inventaire : Event_Log et Item_Instances peuvent diverger (`mods/axiom.inventory/main.py`)

**✅ Résolu (Lot 16, 2026-12-18) :** l'événement `inventory_<action>` est écrit par l'opération au commit, seulement si l'application réussit ; un échec retire le changement du résultat et ajoute un `correction_hint` au tour.

**Constat (audit 2026-12-18) :** dans `handle_inventory_changes`, chaque changement est validé
contre l'état de la base **avant** le tour, puis l'événement `inventory_<action>` est mis en file
immédiatement. L'application réelle (`_apply_inventory_op`, au commit) attrape `InventoryError`
et se contente d'un `logger.warning`. Conséquences :
- deux `remove` du même objet dans un tour passent tous deux la validation (chacun voit la quantité
  d'origine) ; le second échoue à l'application mais son événement est quand même écrit ;
- l'Event_Log affirme un retrait qui n'a pas eu lieu, et aucune correction n'est envoyée au LLM.
**Piste :** valider sur un état simulé cumulatif dans le tour, et ne mettre l'événement en file
qu'après une application réussie (ou `queue_correction` sur échec).
**Priorité :** moyenne.

---

### TICKET-131 — Rewind/fork des croyances : le texte modifié après N n'est pas restauré

**✅ Résolu (Lot 16, 2026-12-18) :** chaque UPDATE de consolidation garde `prev_statement` dans `history` ; `rollback_observations` (rewind et fork) restaure le texte du premier UPDATE postérieur à N. Les croyances mises à jour avant ce correctif n'ont pas d'ancien texte : elles gardent le comportement précédent (texte conservé, `stale = 1`).

**Constat (audit 2026-12-18) :** `rollback_observations` (`mods/axiom.living_memory/observations.py`)
filtre les `sources`, recalcule `proof_count`, ramène `updated_turn_id` à N et pose `stale = 1`,
mais **ne restaure pas `statement`** : `history` ne stocke que `{turn, action}`, pas l'ancien texte.
Une croyance créée avant N puis réécrite après N garde son texte « du futur ». Atténué : `recall.py`
ignore les croyances `stale`. Mais le texte reste visible et éditable dans les UI, et la consolidation
suivante repart de ce texte. Le fork (`fork_observations`) a le même comportement. Le harnais golden
ne couvre pas ce cas (il ne teste qu'une croyance **créée** après N).
**Piste :** stocker l'ancien `statement` dans `history` à chaque UPDATE et le restaurer au rollback ;
ajouter le cas au golden.
**Priorité :** moyenne.

---

### TICKET-132 — Politique de stockage `events` non implémentée (DOC §10.2)

**Constat (audit 2026-12-18) :** `manifest.py` accepte `policy = "events"`. `axiom.world`,
`axiom.turn` et `community.survival` la déclarent. Mais aucun mécanisme d'événements typés
`mod.<id>.<type>` ni de **réducteur pur** enregistré n'existe (aucun `register_reducer`). La
déclaration est donc sans effet. Ce manque n'apparaît ni dans `ETAT_REEL.md` (K9 ne parle que de
`versioned_kv`) ni dans `TODO.md`.
**Priorité :** basse (spec), mais à tracer.

---

### TICKET-133 — Hooks hors tour inexistants (DOC §6.1)

**Constat (audit 2026-12-18) :** aucun hook `on_state_edited` / `on_narrative_edited` (ni
équivalent) n'est déclaré ni invoqué. Les éditions hors tour (édition de message, éditeur de save,
mémoire living via le web, inventaire manuel, canonize) ne préviennent pas les mods. Un mod qui
indexe la narration n'est pas notifié quand elle change. Non suivi dans `ETAT_REEL.md` / `TODO.md`.
**Priorité :** moyenne (profondeur de l'API publique).

---

### TICKET-134 — Activation à chaud absente (D-5)

**Constat (audit 2026-12-18) :** `loader.py` fournit `disable_mod_hot` et
`cancel_disable_next_launch`, mais **aucune activation à chaud**. `/api/mods/toggle` (et Qt)
n'activent un mod qu'au prochain lancement, même un mod de données ou de hooks. Or D-5 prévoit
l'activation **et** la désactivation à chaud pour ces mods. K7 est marqué ✅ dans `ETAT_REEL.md`.
**Priorité :** basse-moyenne.

---

### TICKET-135 — Web : bascule de mod et mutations mémoire pendant un tour en cours (`main_web.py`)

**✅ Résolu (Lot 16, 2026-12-18) :** `AxiomWebHandler._reject_if_turn_busy()` renvoie 409 sur `/api/mods/toggle` et les trois mutations mémoire.

**Constat (audit 2026-12-18) :** `POST /api/mods/toggle` appelle `disable_mod_hot` sans vérifier
`TURN_BUSY`. Désactiver un mod pendant un tour retire ses hooks, emplacements et services au milieu
du step (seuls les patches sont gelés). Même absence de garde pour `_handle_memory_*_mutation`, qui
écrivent dans Facts/Observations/Mental_Models pendant que le tour ou la distillation tournent.
**Piste :** refuser avec 409 (comme `/turn`) ou différer après le tour.
**Priorité :** moyenne.

---

### TICKET-136 — Noyau : tables de mods encore connues du noyau (M1 surestimé)

**Constat (audit 2026-12-18) :** le noyau n'importe plus `mods.*` (vérifié). Mais il **connaît
toujours** les tables des mods :
- `axiom/schema.py` porte la DDL de Facts, Observations, Mental_Models, Item_Instances,
  Inventory_Snapshots, Modifier_Snapshots…, plus une migration SQL vers `Item_Instances` (l.895-940) ;
- `storage_registry.execute_rewind/execute_fork` appellent en dur `ensure_facts_table`,
  `ensure_inventory_snapshots_table`, `ensure_modifier_snapshots_table` et testent
  `Fired_Scheduled_Events`.
« Étanchéité totale » (M1, `ETAT_REEL.md`) est donc exagéré. À rattacher à TICKET-111 (K12).
**Priorité :** basse (dette d'architecture D1/D7).

---

### TICKET-137 — Petits écarts relevés à l'audit du 2026-12-18

**✅ Résolu en partie (Lot 16) :** température (le moteur ne devine plus ; la CLI passe `None` par défaut et suit les réglages, comme Qt et web, `top_p` compris) ; docstring de `rollback_inventory` alignée sur le code (vidage voulu, « C2 ») ; refs de `ETAT_REEL.md` corrigées. **Reste** : l'hygiène de `PENDING.md`, à décider (déplacer les ✅ vers `DONE.md`).

- `axiom/session.py` `resolve_tick` : `if temperature is None or temperature == 0.7` → une
  température de 0,7 **demandée explicitement** est remplacée en silence par celle de la config.
- `mods/axiom.inventory/inventory.py` `rollback_inventory` : la docstring dit qu'un tour sans
  snapshot (save antérieure à TICKET-095) laisse l'inventaire tel quel. Le code (correctif « C2 »)
  **vide** l'inventaire dès qu'un snapshot existe ailleurs. Sur une vieille save, un rewind vers un tour
  d'avant les snapshots efface l'inventaire. Aligner le code ou la doc.
- `ETAT_REEL.md` : références de lignes périmées (`session.py:409-412` → l.454-463 ;
  `session.py:689-695` → l.802-863 ; `main_web.py:356-495` → l.585-720) ; numérotation §5 → §9.
- `PENDING.md` : sa règle (« un ticket terminé part dans `DONE.md` ») n'est pas appliquée,
  une vingtaine de tickets « ✅ résolu » restent dans l'index.

---

### TICKET-138 — Tests : pollution de l'importeur des mods entre tests (dépendance d'ordre)

**Constat (Lot 16, 2026-12-18) :** `tests/test_audit_fixes_lot1_and_lot2.py::test_lot2_k2_runtime_turn_fail`
écrit dans un dossier temporaire un **faux** mod `axiom.minimal_chat` (sans `on_execute_step`) et
le charge. L'importeur du noyau (`axiom/kernel/importer.py`) garde sa racine. Ensuite, dans le même
processus, `from mods.axiom.minimal_chat.main import on_execute_step` résout vers ce faux mod :
- lancé seul, `test_lot2_m3_minimal_chat_respects_auto_commit_and_actor_id` passe ;
- après `test_lot2_k2` (fichier lancé seul), il échoue en `ImportError` ;
- `test_ticket_104_and_exports.py::test_mid_game_fork_vs_source_at_turn_n` échoue aussi s'il suit
  ce fichier (faits non forkés : registre de stockage pollué).
La suite complète passe, grâce à l'ordre de la CI. La fixture autouse de `conftest.py` devrait
remettre à zéro les racines de l'importeur, `sys.modules["mods.*"]` et le registre de stockage des
mods entre deux tests.

**Rouvert (2026-12-24) :** dans l'ordre de la CI tout passe, mais une partie de la suite lancée dans un
autre ordre a donné 7 échecs qui disparaissent quand les tests sont lancés seuls : 4 tests de rewind de
`test_checkpoint.py`, `test_golden_step_full_lifecycle`,
`test_image_generator.py::test_session_integration_image_generation` et
`test_mental_models.py::TestRewindIntegration`. Mesuré avant la sortie du tour (commit `138b4d8`).
Piste : l'état du registre de stockage des mods, non remis à zéro.
**Priorité :** moyenne (fiabilité de la suite).

---

### TICKET-139 — Crashs critiques en production (audit 2026-12-22)

- `axiom/kernel/llm_creator.py:291-297` : `generate_mod` lit uniquement `resp.content`/`resp.narrative_text`, alors que les 3 vrais backends (`GeminiClient`, `UniversalClient`, `OllamaClient`) déplacent le JSON dans `resp.tool_call` via `parse_tool_call()` → `JSONDecodeError` 100 % du temps.
- `mods/axiom.ui.qt/ui/tabletop_hardcore.py:77-81` : référence `self._vector_worker` inexistant (`AttributeError` systématique à chaque mort Hardcore) ; test de mort plus étroit qu'`is_player_death_triggered`.
- `mods/axiom.ui.qt/ui/settings_dialog.py:735-736,757` : `provider == "claude"` passe `claude_api_key`/`claude_model` à `AppConfig` au lieu d'`anthropic_api_key`/`anthropic_model` (`TypeError` sur Test Connection / Browse Models).

---

### TICKET-140 — Fuite massive de descripteurs de fichiers ChromaDB (`RagService._instances`)

- `mods/axiom.rag/main.py:28,54-63` : `RagService._instances` conserve une référence forte permanente vers chaque `VectorMemory` ouvert dès que `base_dir` est passé (défait `WeakValueDictionary`), sans jamais fermer ni évincer les clients ChromaDB (même sur `delete_save` ou entre tests). Sous `ulimit -n 1024`, le lot principal plante à 93 % avec `OSError: [Errno 24] Trop de fichiers ouverts` (804 FDs ouverts en 197 tests).

---

### TICKET-141 — Intégrité persistance, WAL, mémoire vivante, compilation & `regenerate.py`

- **WAL** (`savestore.py:737,1017,1078`, `canonize.py:45`) : `PRAGMA wal_checkpoint(TRUNCATE)` non vérifié + `shutil.copyfile` sans `-wal` → perte silencieuse des derniers tours si lecteur concurrent (utiliser `sqlite3.Connection.backup`).
- **Mémoire vivante** : `LivingMemoryAccumulator._pending` non vidé au rewind (`TICKET-102`) ; `rollback_observations` force `stale=1` même après restauration de `prev_statement` (`TICKET-131`), cachant la croyance au rappel ; `DELETE` du consolidateur irréversible au rewind/fork ; `consolidate.py` ne parse pas les blocs JSON backtickés ; `rollback_observations` suppose `row_factory = sqlite3.Row`.
- **Exports / Saves / Compile** : `pack_universe` (`package.py:92-124`) laisse fuiter `Entities WHERE origin = 'runtime'` (`TICKET-089`) ; `Session.fork()`+`Session.load()` cassé sur saves séparées + `kwargs` brise 1-save-par-fichier ; `State_Cache` divergences casse/aliases/entités inactives (`turn_batch.py` vs `events.py`) ; `compile.py` corrompt `cache_hash.txt` si `output_db` custom, supprime `output_db` avant `replace_with_retry`, hooks `axiom.universe:*` sans `SAVEPOINT` ; `epoch.set_epoch` sans `_write_lock` ; `apply_correction`/`import_save_state` multi-transactions.
- **`regenerate.py`** : `dctx.write_batch = None` fait crasher/désactiver tout mod utilisant `ctx.store.get()` ; zéro garde d'époque + chunk Chroma orphelin si `append_variant` renvoie `False` ; filtre live rate les blocs JSON nus ; `UniversalClient:204` et `ArbitratorEngine.process_turn:339` écrasent encore `temperature == 0.7` (`TICKET-137`).

---

### TICKET-142 — Inventaire : garde anti-cycle, retrait en conteneur, fork objet émergent

- `mods/axiom.inventory/inventory.py:323-341,616-625` : `_subtree_height` et `format_inventory_prompt` sans garde `seen` → `RecursionError` ; `replace_inventory` / `_apply_inventory_row` sans validation de cycle/profondeur.
- `mods/axiom.inventory/main.py:233-250` : `action == "remove"` ignore `container_name`/`container_id`.
- `mods/axiom.inventory/storage.py:80-136` : `fork_item_instances` ne recrée pas les `Item_Definitions` manquantes (crash FK si objet émergent purgé par `refresh_definition`).

---

### TICKET-143 — Noyau, patcher, résolveur, chargeur, store & mods métier

- `axiom/kernel/api.py` : `axiom.help_system:contributions` absent de `PUBLIC_SLOTS` (rejeté par `validate_mod_static`/`test_mod`).
- `axiom/kernel/patcher.py` : faute hors `step_patch_freeze` n'empêche pas la suite des patches du mod fautif dans le même appel ; `_SUSPENDED_*` sans `_freeze_lock` ; `AROUND` qui ré-emballe une exception interne ré-exécute `orig_func`.
- `axiom/kernel/loader.py` & `resolver.py` : fautes de patch ignorées en `STATE_NEXT_LAUNCH` + `is_active`/`_dependency_loaded` ; `cancel_next_launch` ne vérifie pas le parent ; `_can_cascade_hot` cascade indirecte et `version_spec` ; `[storage]` des mods désactivés peut bloquer un mod actif ; ordre des conflits du résolveur (un mod perdant tue un innocent).
- `registry.py`/`store.py`/`mods_cmd.py`/`manifest.py`/`scaffold.py`/`tester.py` : `undeclare_slot` sur `llm_backend`, `mods update` filtre `KERNEL_API`, `MOD.TOML` dans `safe_extract_zip`, `_MOD_ID_REGEX` (`..`/point final), `version_satisfies` pré-releases SemVer, `scaffold` tirets + `activate=False`, `tester` `rglob` + `_RESERVED_NAMESPACES`, chemins relatifs `parts`.
- Mods métier : `axiom.world:custom_rules` isolation par mod + `_resolve_entity_id` sur `target` ; `axiom.time` re-raise `GenerationCancelled` dans `_ask_timekeeper` + tie-breaker `get_in_game_minutes_at` ; `axiom.illustrations` écriture atomique dans `guarded_write` ; `axiom.turn` décalage `in_chat`.

---

### TICKET-144 — Sécurité/concurrence Web, polish UI Qt/Web & harnais golden

- **Web (`main_web.py`, `web/app.js`)** : confinement chemins `/api/universes/import`, `/import-st`, `/api/saves/unpack`, `/api/store/{search,install}` (`repo`), `allow_bundled=False` sur routes mutantes ; `_reject_if_turn_busy()` + `ACTIVE_SESSION_LOCK` sur `/canonize`, `/canonize/apply`, `/inventory/move`, `/memory/extract`, `/memory/*`, `/mods/action`, `/session/start` ; `GenerationCancelled` → 409 sur `/regenerate` & `/edit-message` ; `TURN_CANCEL` non écrasé dans `/canonize` ; cascade `STATE_NEXT_LAUNCH` sur `axiom.ui.web` ; sélecteur `.tab-btn` dans `web/app.js:4188`.
- **Qt** : `axiom.help_system` efface les tooltips au retrait à chaud ; `MainWindow.retranslate_ui` préserve la visibilité du menu Aide ; `ModsDialog` inversion bouton safe-mode & garde tour en cours ; `TabletopView` `_resume_turn_id(0)` + `hero_intent` & garde `turn_id <= 0` en régénération.
- **Harnais golden (`golden_harness.py`)** : collision clé `""` inventaire + tri `children`, lignes futures orphelines si `at_turn == present`, `Observations.history`/`updated_turn_id`, lecture thread-safe du registre, garde `int(o)` sur sources non numériques.

---

### TICKET-145 — Noyau : la décision du Héros (mode Companion) reste dans `Session`

`Session._get_hero_decision` appelle l'IA avec `axiom.prompts.build_hero_decision_prompt` : c'est de la
logique de jeu dans le noyau (D1). `format_entity_stats_block` y reste pour cette raison, le mod
`axiom.turn` l'importe. **Piste :** hook avant le tour, fourni par un mod Companion. À rattacher à TICKET-111.

---

### TICKET-146 — Docs API : pages sur des modules déplacés

`docs/api/runtime.md` et `docs/api/memory.md` demandent encore à Sphinx de documenter
`axiom.chronicler`, `axiom.time_system`, `axiom.modifiers`, `axiom.facts`, `axiom.factextract`, partis dans les
mods en octobre. Pages vides ou en erreur à la génération.

---

### TICKET-147 à 149 — Relevés par la review hostile du 2026-12-24

- **147** : `axiom/kernel/dev.py` purge les modules du mod rechargé ; un patch de secours (`__code__`) d'un autre
  mod reste sur l'ancienne classe et `get_active_patches()` le dit toujours actif (contraire à D13). Vaut pour
  tous les mods. Ne touche pas `axiom mod dev` seul (un seul mod chargé). Piste : reposer les patches après
  rechargement.
- **148** : préexistant au déplacement du tour. `He says {"well": ok} then leaves` est enregistré `He says`, alors
  que le joueur a vu toute la phrase. Pistes : ne couper que ce qui ressemble au schéma du tour ; refuser
  d'enregistrer une variante vide.
- **149** : préexistant. `axiom.turn` et `axiom.minimal_chat` sont protégés par `conflicts`, pas un pipeline tiers
  qui ne déclare rien. La régénération n'appelle déjà que le dernier (`invoke_last_hook_unguarded`) ; pour
  `execute_step`, vérifier d'abord qu'aucun mod ne s'y accroche comme observateur.
- À traiter avec TICKET-111 : `ArbitratorResult` porte un nom et des champs de JDR dans le noyau.

---

---

## Décisions utilisateur du 2026-12-24 — TICKET-099 et 150

| N° | Titre | Résolution |
|----|-------|------------|
| TICKET-099| **Clés Fireworks intégrées expirées (2026-06-30) mais `BUILTIN_KEYS_ENABLED = True`** → un nouvel utilisateur est configuré par défaut sur des clés mortes | ✅ résolu (2026-12-24 : clés, interrupteur et réglage par défaut supprimés : chacun met sa clé, un nouveau joueur part sur l'IA locale) |
| TICKET-150| **Myria : le joueur n'a pas de personnage** → tout objet, lieu ou stat donné au joueur est refusé, et l'IA reçoit la consigne de raconter un échec | ✅ résolu (2026-12-24 : fiche dans `universes/Myria/entities/player.toml` ; toute partie sans joueur en reçoit un, parties et copies existantes complétées) |
| TICKET-151| **`axiom play` affiche toutes les introductions à la suite, avec la ligne `---VARIANT---`** (Myria en a deux), au lieu de la première | ✅ résolu (2026-12-24 : seule la première introduction est affichée et enregistrée) |
| TICKET-152| Mods sans code : objets, personnages, lieux et événements n'étaient pas lus depuis `data/` | ✅ résolu (2026-12-24, `Mods/phase-2-mods-sans-code/`) |

### TICKET-099 — Clés intégrées expirées toujours proposées

**Découvert le 2026-09-22** (mise à jour du site). `core/builtin_keys.py::BUILTIN_KEYS_ENABLED` vaut
encore `True`, alors que le pool Fireworks prépayé a expiré le 2026-06-30 (TICKET-062 item 2). Au premier
lancement, `apply_beta_defaults()` configure donc le backend `fireworks` sur des clés mortes : le premier
tour d'un nouvel utilisateur échoue au lieu d'afficher « ajoute ta clé dans les Réglages ».
La bannière du site qui annonçait ces clés a été retirée le 2026-09-22.

**Options.** (a) passer `BUILTIN_KEYS_ENABLED = False` (le commentaire du module prévoit exactement ce
cas : rien n'est supprimé, réactivable) ; (b) renouveler/recharger le pool.
**Priorité :** haute pour l'expérience d'un nouvel utilisateur — une ligne à changer une fois décidé.

---

> Tickets 100→105 : bugs trouvés par la critique du système de mods (`maintenance/Mods/CRITIQUE.md`)
> et **confirmés** par l'arbitrage (`maintenance/Mods/ARBITRAGE.md`, rangs 3/6/16/21/22/24).
> Décision utilisateur D-1 (2026-09-26) : corriger **tout de suite**, en tickets normaux, hors chantier mods.

### TICKET-150 — Nouvelle partie dans Myria : le joueur n'a pas de personnage

**Constat (essai de l'application web, 2026-12-24) :** aucun univers fourni ne définit d'entité joueur, et
`create_save` n'en crée pas (`create_player_entity` n'est appelé que par le Studio). Le tour joue pour `player`,
qui n'existe pas dans `Entities` : `axiom.inventory` répond `Unknown holder: entity:player`, `axiom.world`
`Unknown entity: player`. Rien n'est enregistré, et le tour suivant reçoit « the previous action failed ».
La fiche du joueur et son lieu sont absents de l'écran. Antérieur aux mods. Les tests ne le voyaient pas : ils
ajoutent `player` à la main.

**Piste :** dans `create_save`, si l'univers n'a pas de personnage joueur, créer `player` (origine `runtime`,
nom et description choisis à la création). **À décider :** ses valeurs de départ (Myria : Health 100, Arcane
Focus 100, Coin 50, lieu `gilded_compass` ?), à écrire de préférence dans l'univers. Les parties existantes
sont aussi à compléter.

---

---

## TICKET-153, 155 et 158 — demandés par l'utilisateur le 2026-12-24

| Ticket | Sujet | Statut |
|---|---|---|
| TICKET-153| **Installation « tous / aucun / au choix » (DOC §4.4) absente** : tous les mods officiels sont actifs au premier lancement, on décoche ensuite | ✅ résolu (2026-12-24 : une question au premier lancement, dans l'application, le navigateur et le terminal ; `axiom mods preset all|minimal`) |
| TICKET-158| **Règles : une stat absente vaut 0** (`axiom/rules.py`) → « Health <= 0 » (`mortal_collapse` de Myria, cible `*`) se déclenche aussi pour une faction ou un PNJ sans vie définie, dès qu'une de ses stats change | ✅ résolu (2026-12-24 : une condition sur une stat que le personnage n'a pas n'est jamais vraie, `!=` compris) |
| TICKET-155| **Créateur de mods par IA absent de l'application de bureau** (web et terminal seulement) ; jamais essayé avec une vraie IA | ✅ résolu (2026-12-24 : bouton dans le gestionnaire de mods ; le mod installé démarre sans redémarrage, web compris) ; l'essai avec une vraie IA reste à faire |
| TICKET-160| **Tour non enregistré quand l'IA oublie le bloc de données** | ✅ résolu (2026-12-24 : le bloc seul est redemandé quand il manque, et les réponses passées sont remontrées avec leur bloc : l'IA imite ce qu'elle voit ; 0 bloc sur 6 avant, 6 sur 6 après sur le même essai) |
| TICKET-162| **Objet repris compté deux fois** (l'IA écrit « add » au lieu de « move ») | ✅ résolu (2026-12-24 : un ajout d'un objet déjà dans la scène, ou que le joueur a eu, devient un déplacement, sauf achat ; les déplacements incomplets des IA sont compris ; 9 actions sur 9 justes en partie réelle avec DeepSeek) |
| TICKET-083| **Croyances : fuite temporelle au rewind** | ✅ résolu (2026-12-24 : une croyance écrite après le tour visé, à partir de tours annulés, est effacée) |
| TICKET-084| **Budget de prompt `living` jusqu'à 3×** | ✅ clos sans suite (2026-12-24 : mesuré, environ 2 000 caractères sur 42 000) |

## TICKET-172 — Mémoire par le sens inefficace hors de l'anglais (clos le 2026-12-25)

Mesuré avec le vrai modèle, 250 tours de vrais récits français, faits cachés à la fin d'un tour, bon tour dans les 5 premiers :

| | avant | après | après, mots-clés seuls |
|---|---|---|---|
| question directe | 0/8 | 7/8 | 7/8 |
| phrase de joueur, avec d'autres mots | 2/16 | 6/16 | 5/16 |
| texte donné au narrateur | 6 180 caractères | 1 720 | 1 950 |
| ajout d'un tour / recherche | 61 / 51 ms | 127 / 94 ms | 38 / 48 ms |

- Tours découpés en passages de 500 caractères ; deux passages au plus par tour, un par fiche de lore.
- Le premier résultat de chaque méthode a toujours sa place ; mots-clés sans accents, chinois et japonais compris, efficaces dès le premier tour.
- Modèle ONNX, sans PyTorch : environ 140 Mo de mémoire au lieu de 800. Téléchargé en arrière-plan ; d'ici là, mots-clés.
- Option `axiom.rag:semantic` (TICKET-173). PyTorch ne sert plus qu'au tri fin, facultatif.
- Anciennes parties : souvenirs gardés, retrouvés, sans charger PyTorch (vérifié avec une mémoire créée par l'ancienne version).
- Modèles multilingues essayés : pas mieux dans des récits (2 à 5/16), meilleurs sur des faits courts (12/16 contre 7/16 en premier),
  mais 400 Mo de mémoire. Piste pour les faits de la mémoire longue et les fiches de lore, non retenue pour l'instant.
- Limite : sans mot commun avec le récit, la plupart des souvenirs restent introuvables (10/16).

## TICKET-173 — Options des mods et profils, partie moteur et bureau (2026-12-25)

Mod `axiom.options` : un onglet « Performances » dans les réglages, un slot où chaque mod inscrit ses options avec ce qu'on perd,
des profils (Automatique, Léger, Équilibré, Complet, ceux du joueur). Automatique : tout avec une IA en ligne, consignes courtes
avec une IA locale. Sept options : monde raconté à l'IA, tours relus, seconde lecture, objets du monde, monde hors champ, mémoire
longue, recherche par le sens.

Mesuré sur Myria, huit tours en français, vraies IA (DeepSeek V4 Flash et Gemma 12B) :

| | Complet | Léger |
|---|---|---|
| consignes, tour 1 / tour 8 (caractères) | 43 400 / 47 600 à 51 700 | 24 900 / 32 300 à 33 900 |
| demandes à l'IA pour huit tours | 19 à 21 | 10 à 13 |
| durée d'un tour, DeepSeek / Gemma | 8 à 10 s / 13 à 29 s | 4 à 9 s / 9 à 15 s |
| déplacement du joueur compté | oui | non, avec les deux IA |

Une seule partie par case : ordre de grandeur, pas une statistique. En Léger, l'IA cite toujours les bonnes puissances du pays.

**Mods saboteurs** (`collab/compte2/rapports/mods.md`, A à I ; 2026-12-25). Avant et après chaque intervention d'un mod, le tour est
photographié et vérifié : une valeur absurde (récit vide ou nombre, durée en texte, stats effacées) éteint le mod qui l'a mise, et
rien de ce qu'il préparait n'est gardé. Une écriture qui échoue à l'enregistrement éteint son mod, le tour est enregistré sans elle.
Disque plein ou fichier occupé : aucun mod accusé. Stockage cassé : les tours continuent, retour et copie disent quel mod les
empêche. Mise à jour de données qui plante : ce mod seul s'arrête. Le terminal dit qu'un mod s'est arrêté. Reste : une écriture déjà
faite par le même mod, avant celle qui échoue, est gardée.

**TICKET-171, carte : partie moteur** (2026-12-25 ; demandes de `collab/compte2/rapports/carte.md`). `Session.world_map()` rend la
carte telle que le joueur la connaît : lieux visités, voisins, lieux nommés dans le récit, durées ; rien de plus n'est enregistré,
tout vient des déplacements déjà notés. `take_turn(..., travel_to=lieu)` : trajet le plus court entre lieux connus, durée
garantie, arrivée garantie sauf si le récit l'empêche. Univers : `[travel]`, `minutes` par chemin, `[[encounters]]` dans `map.toml`.
Terminal : `/map` et `/go <lieu>`. Myria : grands trajets en train ou en bateau (1 à 2 jours, au lieu de 9 à 20 jours à pied).
Essayé avec DeepSeek V4 Flash et Gemma 12B : arrivées, durées et rencontre justes dans les six voyages. Limites : un déplacement
raconté, sans la carte, dépend toujours de l'IA ; pas de rencontre hors des voyages demandés sur la carte.

**TICKET-171, personnages : ce qu'ils pensent du joueur** (2026-12-25). Mod officiel `axiom.relations`. À chaque tour, l'IA dit qui a
changé d'avis sur le joueur, et pourquoi ; le moteur garde la somme et les raisons, puis les redonne au narrateur : sept degrés, de
« vous déteste » à « vous est dévoué ». Un personnage absent n'est rappelé que si le sentiment est fort. Visible sur les fiches
(bureau, site) et dans `/stats` ; corrigeable d'un clic comme le reste des comptes du tour. Suit retours et copies (journal du mod).
Nouvel emplacement `axiom.world:character_notes` pour les fiches ; `"check"` d'un champ de réponse accepte `only_adds` et `ask`.
Essayé avec DeepSeek V4 Flash et Gemma 12B (sept tours) : bagarre, promesse et vol retenus par les deux. La seconde lecture effaçait
d'abord le vol : elle peut maintenant ajouter, plus retirer. Une promesse trahie a été oubliée une fois sur trois.
Seconde lecture, récits piégés avec DeepSeek : 36/48, 39/48 avant ; mêmes récits en échec, écart dans le bruit.
Terminal : comptes du tour sous le récit, `/changes` et `/undo <numéro>`.

**TICKET-171, rancunes hors champ** (2026-12-25). `mods/axiom.relations/behind.py`. Un personnage ou une faction qui en veut au joueur,
ou lui doit beaucoup (20 points ou plus), et qui est séparé de lui depuis une heure de jeu, fait UNE chose avec ses moyens. Le joueur ne
la voit pas : le narrateur la fait revenir par son premier signe (une lettre, un prix, des dockers), puis elle s'affiche sur la fiche.
Au plus une demande courte à l'IA toutes les six heures de jeu, une action par jour et par personnage, deux en attente ; pressée après
trois tours, abandonnée après quinze. Suit retours et copies. Option « Amis et ennemis agissent dans votre dos », éteinte en Léger.
La liste d'un champ `only_adds` garde maintenant les deux avis de la seconde lecture : le premier compte (règle dans le mod).

**Noms des mods officiels** (2026-12-25). Dix-sept noms et descriptions réécrits pour un joueur, en 10 langues : « Inventaire Imbriqué
Émergent » devient « Inventaire », « Mémoire Vectorielle (RAG) » devient « Recherche dans le passé ». Les identifiants ne changent pas.

**Deux parties de 40 tours** (2026-12-25, Myria, DeepSeek V4 Flash, un joueur joué par une IA ; aucun mod en panne, aucun tour perdu).
Bien : les relations et les actions hors champ reviennent au bon moment, un nom donné au tour 1 est retrouvé au tour 28. Corrigé :
- Mémoire : 5 à 7 blocs de cinq tours sur 16 ne donnaient AUCUN fait (le modèle rendait une liste vide). L'IA dit d'abord ce que le
  passage a changé, et relit un long passage resté vide : 16 sur 16.
- « L'histoire jusqu'ici » était recopiée au lieu d'être résumée (17 700 caractères au tour 40, pour 7 000 demandés). Chaque partie
  trop longue est résumée à part, sous forme de liste (`story.shorten`).
- Un endroit absent de la carte (pension, entrepôt) laissait le joueur au lieu d'avant : 8 relectures sur 9 justes, 0 avant.
- Écouter ou être poli gagnait l'amitié de chaque inconnu : 0 sur 18 essais, 6 avant.
- Les comptes du tour montraient « Santé 80,01 -> 80,014 » à chaque tour : le temps qui passe n'y est plus, les nombres sont arrondis.
- L'action hors champ s'écrivait parfois en anglais dans une partie en français.

**Suites des parties de 40 tours et du compte 2** (2026-12-25).
- Un objet reçu, puis rangé au tour suivant, reste un seul objet (sauf s'il est payé, ou s'il y en a plusieurs).
- « Quelques pièces » sont payées : 3 relectures sur 3, 0 avant.
- Après une nuit ou un long trajet, le narrateur sait que le bateau est parti et que les rendez-vous d'avant sont passés.
- La vérification d'un monde signale une règle dont l'événement a été effacé. Genres de stats traduits dans les dix langues ; « e.g. »
  retirés des réglages d'IA ; `axiom mod generate --change <id> "..."` modifie un mod installé.
- « Je dors jusqu'au matin » était ignoré quand une discussion était en cours (4 à 5 essais sur 6) : l'action du joueur est redite
  après les notes des mods ; 14 nuits sur 16 passent.

**Texte envoyé à l'IA allégé** (2026-12-25). Mêmes sauvegardes au tour 41 : 94 000 → 72 000 et 108 000 → 85 000 caractères.
- Les tours que le résumé raconte déjà quittent la conversation ; au moins les 10 derniers restent, et tout ce que le résumé n'a pas
  encore dit. Sans la mémoire vivante, rien ne change (20 tours).
- En échange, 4 passages d'époque reviennent mot pour mot, choisis dans toute la partie selon ce que dit le joueur.
- Factions dont personne ne parle : une phrase. Personnages absents : la raison la plus forte. Notes des vieux blocs de données retirées.
- Corrigé : le premier personnage du monde (un empereur lointain) était envoyé à chaque tour avec sa fiche, comme « présent ici ».
- Mesures, IA réelle, avant / après : 48 questions sur des détails des tours 1 à 30, 42 / 43 justes ; 20 suites d'histoire jugées en
  aveugle dans les deux ordres, 13 / 15 préférées ; blocs de données rendus, 15 / 14 sur 20 ; comptes du tour sur récits piégés, 75 à 79 % / 75 %.
- Partie réelle de 40 tours : 69 000 caractères au plus (92 000 avant), 61 000 à 69 000 à partir du tour 18, aucun mod en erreur.

**Relecture hostile de tout ce qui a changé depuis `490ffbe`** (2026-12-25), défauts vérifiés puis corrigés :
- Un résumé vide, coupé ou refusé par l'IA remplaçait l'histoire jusqu'ici : il est refusé, l'ancien reste et la lecture recommence.
- Annuler une blessure ne rendait pas la vie quand une jauge bouge avec le temps ; une seconde potion ramassée au tour suivant
  disparaissait sans trace (elle est maintenant montrée « non comptée », un clic la compte) ; l'argent d'une vente paie l'achat du même tour.
- Retrouver un souvenir marche en chinois, en japonais et avec les mots courts (« clé »). Rendre ce qu'on a volé compte.
- Un personnage mort ou prisonnier n'agit plus hors champ ; avec une IA locale, cette fonction est éteinte, et rallumable (`"local": False`).
- Copie d'une partie : les objets dans un sac restent corrigeables. Durée absurde donnée par l'IA : bornée, le temps ne s'éteint plus.
- Mods : `pytest` est installé avec l'application (sans lui, tout mod avec des tests était refusé) ; un mod éteint qui quitte ne bloque plus le
  démarrage ; les fichiers cachés (`.env`), les liens et les environnements Python d'un mod ne partent plus à l'IA ; changer deux fois un exemple
  garde les deux changements ; « Retirer » écarte toutes les copies ; les données d'un mod absent suivent le retour en arrière si leur table a `turn_id`.
- L'argent réglé par un mod (`"source"` dans le changement de stat) est montré, mais ne se corrige pas seul.
- Interfaces, bureau et site : citer un lieu ne téléporte plus (il faut la phrase « Je vais à : … ») et choisir un chemin garde le texte déjà
  écrit ; en mode Normal, la mort est annoncée au joueur et au narrateur, une seule fois ; un objet pris par un autre porte son nom ; quitter
  pendant l'écriture rend l'action (bureau) ; la croix et Échap demandent avant de jeter ce qui est saisi ; une correction refusée se recoche.
- Un monde créé par les cinq questions porte le nom choisi pour la partie, chez l'IA aussi. Règles (site) : la fiche vient sous les yeux,
  « −5 » et « -2,5 » sont compris. Paramètres (bureau) : recherche sans accents, la page ne saute plus. Téléphone de 360 px : en-tête sur deux lignes.

**Documentation, tutoriels, traductions** (2026-12-25)
- Partie réelle de 40 tours : aucun tour perdu, aucun mod en erreur, environ 0,13 $. Défaut trouvé et corrigé : « je retourne voir Maela »
  était ignoré quand elle est ailleurs (`_named_elsewhere`, `prompt_sections.py`) ; 4 essais réels sur 4, et parler *d'elle* ne déplace personne.
- Manuel des utilisateurs, `docs/manual/`, en anglais et en français (`page.md`, `page.fr.md` ; crochet `_french_page` de `docs/conf.py`) :
  installer, jouer, créer un monde, créer ses mods, paramètres, pannes. Dans ces pages, `**…**` est un libellé de l'écran et `__…__` tout autre mot en
  gras : `tests/test_manual.py` compare les libellés à l'interface, installe et essaie les trois mods donnés en exemple, dans les deux langues.
- Accueil de la doc par usage, `README.md` ramené de 396 à une centaine de lignes, captures refaites, guides relus, français complété.
- Mod écrit à la main : une faute dans `data/` est dite dès l'ouverture (avant : le mod semblait allumé et la partie l'ignorait) ; un `mod.toml`
  illisible est signalé en haut de la liste des mods (`unreadable_mods`), bureau et site.
- Bureau : un nom de lieu long ne coupe plus la colonne de droite.
- Préréglages de stats, noms des mondes, distances de la carte et autres textes en dur traduits dans les 10 langues.
