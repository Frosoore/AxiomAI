# PENDING — tickets à étudier

> Règle de vie du fichier : un ticket **terminé** part dans `DONE.md` (trace condensée) et
> **disparaît d'ici**, index compris. Ne restent dans PENDING que les tickets ouverts,
> différés ou en attente d'une validation utilisateur.

## Index des tickets

| N°        | Titre                                                          | Statut    |
|-----------|----------------------------------------------------------------|-----------|
| TICKET-017| Temps causal : `major_event_description` ignoré + **time-skip Chronicler** (spec §6.4) | ouvert (partiellement couvert par TICKET-018, domaine Pilier 5/Gemini) |
| TICKET-057| 📋 Doc intégrée à l'app GUI (tooltips, bouton « explique cette page », quick tour, annuaire) | 🔄 ouvert — **contenu jugé trop succinct (2026-06-13), à enrichir** (cf. [[project-doc-chantier]]) |
| TICKET-059| Test threadé flaky : `test_generation_cancel.py::test_registre_cancel_active_generations` (passe en isolation, flanche sous charge) | ouvert — fiabilité de la suite |
| TICKET-061| i18n : placeholders/titres encore en dur dans les éditeurs du Studio | ouvert — mineur (textes traduits le 2026-12-24 ; il reste environ 25 infobulles en anglais dans les éditeurs) |
| TICKET-062| 🚀 **Préparation bêta publique** : items 1/2/4 ✅ **validés GUI (2026-06-13)** ; reste **check Windows** + **screens/GIF** | ouvert — chantier, priorité haute |
| TICKET-067| Suite de tests : **segfault** quand `test_ambiance_manager.py` (Qt multimédia) précède `test_arbitrator.py` (import torch→triton) — `pytest tests/` plante, chaque moitié passe seule | ouvert — fiabilité de la suite, environnement (Python 3.14/Fedora) |
| TICKET-069| **Validation Windows sur machine réelle** : 🔄 **gros lot fait les 2026-06-14** (crash WinError 32 résolu, classe connexion-non-fermée corrigée moteur+app, suite 753✅, **`run.bat`/startup_check OK + `main.py` atteint la boucle d'événements sans crash**, **audio requalifié quasi nul** : Ogg/FLAC/AAC supportés sur Win11 + aucun asset audio embarqué — cf. `TICKET-062-windows-support/CHANGELOG.md`). Reste : **un vrai tour de jeu GUI** + génération d'images locale | ouvert — bien allégé |
| TICKET-070| **torch ne charge pas sous Windows** (`OSError WinError 126`) : **VC++ Redistributable x64 manquant**. App dégradée gracieusement (no-op + warning) ; **diagnostic FAIL actionnable** (`_check_embedding_runtime`) **+ alerte GUI au lancement** avec lien de téléchargement (`ui/runtime_check.py`, i18n ×10, marqueur « ne plus afficher »). `requirements.txt` impossible (composant système, pas un paquet pip). Reste action utilisateur → **installer vc_redist.x64.exe** | ouvert — environnement (code côté app = FAIT) |
| TICKET-085| **Cache BM25 : `collection.get()` plein corpus tourne encore au cache-hit** (seul le build d'index est caché) | ouvert — QA Hindsight 2 (2026-06-19), micro-opt mineure |
| TICKET-154| **`workers/` reste hors du mod de l'interface de bureau** : ces fichiers ne servent qu'à Qt mais sont à la racine ; `core/` (traductions, univers fournis) est partagé par les deux interfaces. Le web, lui, est rangé dans `axiom.ui.web` (2026-12-24) | ouvert — mineur, à grouper avec TICKET-157 |
| TICKET-156| **Outils annoncés par la vision et absents** : détection d'état caché en mode dev (DOC §5.3), inspecteur de prompt par mod et mesure du coût des hooks (§12, facultatifs) | ouvert — mineur |
| TICKET-157| **Refaire toutes les interfaces** (web, bureau) : jugées trop ardues, pas assez claires (utilisateur, 2026-12-24) | ouvert — à terme ; à grouper avec TICKET-154 |
| TICKET-169| **Reste après la relecture hostile du 2026-12-25** (moteur, partie, interfaces, mods) | ouvert |
| TICKET-167| **Agent « créateur de mods »** avec code, y compris bizarres | ouvert — confié au compte 2 (`collab/compte2/PROMPT.md`) |
| TICKET-170| **Agent « modpacks »** : ajouter, retirer et combiner des mods pendant de vraies parties | ouvert — confié au compte 2 (`collab/compte2/PROMPT.md`) |
| TICKET-171| **Fonctions à refaire** : liste et raisons (carte en premier) | ouvert — ordre à choisir par l'utilisateur |
| TICKET-173| **Options activables par mod, profils de performance, mode Léger** | moteur et bureau faits, voir `DONE.md` ; reste le site et le créateur de mods IA (compte 2) |
| TICKET-159| **Version française de la doc incomplète** : 37 paragraphes (mémoire, sauvegardes, format des univers) s'affichent en anglais | ouvert — mineur |

Tickets 100→106 : issus du cadrage du système de mods (`Mods/`). Tickets résolus/clos : voir `DONE.md` (**086, 087, 091, 092→098 clos le 2026-09-22** ; 001→056 sauf 017, 058→060, **071**, **072→082** (lot Hindsight, commités), **+ lot validations GUI du 2026-06-13 : 050, 062 items 1/2/4, 066, 068**).
Réserves portées dans `DONE.md` : TICKET-058 (activer GitHub Pages — droits admin — puis
relancer le job `deploy`). TICKET-054 (i18n) **validé GUI le 2026-06-13**.


---

## TICKET-017 — Temps causal : `major_event_description` ignoré + time-skip Chronicler non implémenté

**⏳ OUVERT — partiellement couvert (2026-06-07).** Depuis TICKET-018, un grand saut temporel franchit
un palier de minutes et **déclenche bien le Chronicler** (le monde évolue pendant un long voyage), ce qui
couvre l'essentiel de l'intention §6.4. **Reste à faire** : le champ `major_event_description` renvoyé par
le Timekeeper n'est toujours **pas consommé** — soit l'exploiter (ex. forcer un World Turn sur événement
majeur explicite, indépendamment du palier), soit le retirer du prompt pour cesser de payer ces tokens.
Constat d'origine ci-dessous.

**Constat (`axiom/prompts.py:898,902-903` ; `mods/axiom.turn/arbitrator.py:300-311`).** Le prompt Timekeeper
demande au LLM un champ `major_event_description` (« Arrived at Hemlock », « Defeated the Goblin King »…),
mais `process_turn` ne lit que `elapsed_minutes` (l.310-311) : le champ est **parsé puis jeté**. On paie
des tokens pour une sortie inutilisée.

En parallèle, l'**edge case spec §6.4 « Time skip narratif »** (« si `elapsed_minutes > 480` (8h),
déclencher le Chronicler **avant** de retourner le résultat, pour que le monde évolue pendant le
voyage ») **n'est pas implémenté**. Les deux pointent vers la même fonctionnalité manquante : un grand
saut temporel devrait faire évoluer le monde.

**Ce qui serait à faire :**
- Soit **implémenter** le time-skip : si `elapsed_minutes` dépasse un seuil (ou si
  `major_event_description` est non-null), forcer un World Turn (`chronicler.force_trigger`) — ce qui
  redonne du sens au champ.
- Soit **retirer** `major_event_description` du prompt Timekeeper pour cesser de payer des tokens inutiles.

**Priorité :** moyenne (fonctionnalité spec manquante + léger gaspillage tokens). Lié à TICKET-018.

---

## TICKET-057 — 📋 Doc intégrée à l'app GUI — **contenu à enrichir**

**Feature planifiée** (décidée le 2026-06-12, cf. mémoire [[project-doc-chantier]]). Rendre l'app
auto-explicative, en **4 briques** :
1. **Tooltips au survol** de chaque élément.
2. **Bouton « explique cette page »** par page (présente chaque élément de la page).
3. **Quick tour** de départ.
4. **Annuaire global cherchable** (référence + explication des éléments de l'app).

**Structure livrée et VALIDÉE en GUI (2026-06-13)** : les 4 briques sont en place et marchent
(registre `ui/help_system.py::PAGES`, dialogues `ui/help_dialogs.py`, 10 langues, toggle tooltips).

**⚠ Reste à faire — le seul point qui rouvre le ticket (retour utilisateur 2026-06-13) :** le
**contenu textuel est jugé trop succinct**. Les explications (tooltips + « expliquer cette page »
+ annuaire) doivent être **étoffées** : phrases plus complètes, contexte/exemples, pourquoi de
chaque réglage, pas juste un libellé reformulé. Travail = ré-écriture des ~242 clés `doc_*` dans
`core/locales/*.toml` (EN d'abord, puis propagation 10 langues), périmètre `core/locales/` (pas de
code). Outil de repérage des trous : `python tools/doc_check.py`.

---

## TICKET-059 — Test threadé flaky : `test_registre_cancel_active_generations`

**Constat (2026-06-12, repéré en finissant TICKET-056).** `tests/test_generation_cancel.py::`
`test_registre_cancel_active_generations` est **non déterministe** : il passe **3/3 en isolation**
mais **flanche par intermittence** quand il tourne dans un lot chargé (ex. 9 suites en série). Le test
n'a **aucun rapport avec TICKET-055/056** (il utilise un fake `BlockingGen(BaseDbTask)` qui lève sa
propre chaîne « annulé » ; il n'exécute pas `populate_entities` ni de code traduit) — la flakiness
**préexiste**.

**Cause probable.** Le test lance un vrai `threading.Thread(target=task.run)`, attend des événements
via `started.wait(timeout=5)` / `worker.join`, et vérifie le **registre global** des générations
actives (`active_generation_count()`, `cancel_active_generations()`) + un signal Qt
`cancelled.connect(got.append, Qt.DirectConnection)`. Sous charge/ordonnancement de threads, une
fenêtre de course fait que l'assertion (`active_generation_count() == 1`, ou `got == ["annulé"]`)
tombe au mauvais instant. Sensible au timing, pas à la logique.

**Pistes :** remplacer les attentes par des `Event`/condition synchronisés plutôt que des `sleep`/
fenêtres implicites ; s'assurer que le registre est bien nettoyé/isolé entre tests (fixture de reset) ;
éventuellement marquer le test pour qu'il tourne sérialisé/isolé. **Ne pas** masquer en augmentant
aveuglément les timeouts.

**Priorité :** basse (n'affecte pas le produit ; gêne seulement la fiabilité de la suite en lot).

---

## TICKET-061 — i18n : placeholders/titres encore en dur dans les éditeurs du Studio

**Mise à jour 2026-12-24 :** la liste ci-dessous est faite ; restent les `setToolTip("…")` en anglais de
`mods/axiom.ui.qt/ui/widgets/`.

**⏳ OUVERT (2026-06-12, découvert pendant la suite du TICKET-057).** Le balayage des chaînes en dur
de `ui/` a corrigé la vue setup, le Studio (labels temp/top-p), la loading view et le dialogue
persona ; restent des chaînes anglaises en dur **dans les éditeurs internes du Studio** (zone déjà
en « dette assumée » côté doc) :

- `ui/widgets/story_setup_editor.py:53,57` — placeholders "Tag ID (e.g., race)" / "Question Text"
- `ui/widgets/scheduled_events_editor.py:63` — placeholder "Month 1, Month 2, ..."
- `ui/widgets/populate_tab.py:80` — placeholder d'exemple "e.g. 'Add a group of 3 rival merchants...'"
- `ui/widgets/map_editor.py:130` — titre de dialogue "Distance (km)"

À faire : clés i18n ×10 langues + branchement `tr()` (+ retranslate si l'éditeur reste vivant au
changement de langue). Les placeholders purement techniques (URLs, noms de modèles dans les
settings) sont volontairement exclus.

---

## TICKET-062 — 🚀 Préparation bêta publique (testeurs app + librairie)

**Décision utilisateur (2026-06-12).** Le projet est jugé assez mûr pour recruter des
bêta-testeurs (app GUI + lib `axiomai-engine`). Chantier de préparation, par sous-items :

1. **Univers par défaut embarqué** — fondé sur **Myria**, la fiction de l'utilisateur.
   **✅ Univers créé (2026-06-12)** : `universes/Myria/` (Universe-as-Code, 40 fichiers, EN),
   adapté du wiki fourni (`myrial_wiki.zip`) — lore book = savoir public seulement, secrets
   (dieux morts, Aléa, Arodan, traque Coalition) dans le global lore côté narrateur ; départ
   jouable à Highport (5 PNJ, carte 18 lieux, 3 questions de setup, 2 événements programmés).
   Compile + pack vérifiés ; `.gitignore` restructuré (`universes/*` + `!universes/Myria/`,
   cache exclu). Noms inventés pour les placeholders du wiki listés dans son README.
   **✅ Câblage premier lancement fait (2026-06-12)** : `core/bundled_universes.py` branché
   dans `main.py` — une offre par univers à vie (`installed_bundles.txt`), jamais
   d'écrasement, cache recompilé par la découverte Hub ; détail dans
   `maintenance/TICKET-062-univers-par-defaut/`.
   **✅ VALIDÉ GUI (2026-06-13).** Reste optionnel : relecture canon fine ; version FR.
2. **Clés Fireworks.ai embarquées dans le repo** — **✅ FAIT (2026-06-12)** : 4 clés fournies
   par l'utilisateur (AXIOMAI-0/1 à 6 $, AXIOMAI-2/3 à 1 $, **expirent le 2026-06-30**),
   embarquées obfusquées (inversion + base64) dans `core/builtin_keys.py`, utilisées seulement
   sans clé utilisateur, **rotation automatique** sur 401/402/403/429
   (`UniversalClient.fallback_api_keys` + registre `axiom.config.register_builtin_keys` — le
   moteur PyPI ne contient aucune clé). 1ᵉʳ lancement sans config → backend `fireworks`,
   modèles plafonnés « pas chers » (≤ 0,30 $ in / ≤ 1,00 $ out par M tokens), bouton
   « Parcourir… » les modèles avec prix dans Réglages → Cloud. Défaut `deepseek-v3p1` mort →
   `gpt-oss-120b`. **Rotation re-vérifiée en réel (2026-06-12, complétion + streaming)** :
   clé morte en tête → bascule sur clé valide → réponse OK. **Kill-switch ajouté** :
   `core/builtin_keys.py::BUILTIN_KEYS_ENABLED = True` → à `False`, l'offre « clés gratuites »
   est retirée d'un geste (register/défaut bêta = no-ops, pool vide, message « add your key »)
   **sans rien supprimer** (clés/prix/rotation conservés). Détail :
   `maintenance/TICKET-062-clefs-fireworks/`.
   **✅ VALIDÉ GUI (2026-06-13).** ⏰ Reste : après le 2026-06-30, flipper
   `BUILTIN_KEYS_ENABLED=False` (ou renouveler le pool).
3. **Vérifier le support Windows** — **✅ AUDIT CODE FAIT (2026-06-13)**, détail dans
   `maintenance/TICKET-062-windows-support/`. Verdict : moteur/workers déjà Windows-safe
   (pathlib, fermeture sqlite avant replace/unlink, sanitisation des noms de fichiers, hardcore
   conçu pour Windows). **Bugs corrigés** : `run.bat` (plancher Python 3.10→3.11), `#`→`REM` +
   emoji dans `run.bat`/`test.bat`, garde-fou UTF-8 stdout dans `tools/diagnostic.py`.
   **Reste (test machine Windows requis, pas corrigeable à l'aveugle)** : audio `.ogg` (Media
   Foundation ne décode pas Vorbis), install torch/chromadb/PySide6, images locales, run.bat
   de bout en bout.
4. **Outil de diagnostic accessible aux utilisateurs** — **✅ CLI + GUI FAITS (2026-06-12/13)** :
   `tools/diagnostic.py` autonome (`python -m tools.diagnostic`) → rapport copiable ✅/⚠️/❌
   (env, versions libs, embedding caché, config, dossiers, **connectivité backend**), drapeaux
   `--tests` (pytest en 2 lots, contourne segfault TICKET-067), `--offline`, `--json`,
   `--output`, code de sortie = sévérité ; reflète le runtime réel (clés bêta enregistrées).
   Brique GUI : Aide → Diagnostic (`ui/diagnostic_dialog.py` + `workers/diagnostic_worker.py`,
   boutons Actualiser/Tests/Copier/Enregistrer, i18n ×10). Détail :
   `maintenance/TICKET-062-outil-diagnostic/`. **✅ VALIDÉ GUI (2026-06-13).**
5. **Assets de com'** : nouvelles captures d'écran (celles du README datent d'avant la doc
   intégrée/les nouveaux onglets) + **un GIF** de ~30 s d'un tour de jeu pour le README et
   les annonces.

**Canaux de recrutement identifiés** (discussion 2026-06-12) : communauté SillyTavern (l'app
importe leurs cartes — feature à mettre en avant dans le README), r/LocalLLaMA, LinuxFr.org,
itch.io (app), Show HN + r/Python (lib). Prérequis conseillés avant annonce : TICKET-050
(fail-fast 429) **✅ fait** et une CI GitHub Actions **✅ faite** (`.github/workflows/tests.yml`,
2 lots, matrice 3.11/3.12 — reste à confirmer verte au 1ᵉʳ push).

**Priorité :** haute (bloque le recrutement de testeurs). Items 1-2 = cœur de l'onboarding.
**État au 2026-06-13 :** items 1, 2, 4 **validés GUI** ; item 3 (Windows) **audit code fait +
bugs scripts corrigés** (reste un test sur vraie machine Windows) ; **reste à produire : item 5
(screens/GIF)** — et le test Windows réel quand une machine sera dispo.

## TICKET-067 — Suite de tests : segfault Qt multimédia + torch/triton

**Découvert le 2026-06-12** en validant TICKET-066 (la grande suite plantait).

`pytest tests/` segfault systématiquement au début de `test_arbitrator.py` :
`Fatal Python error: Segmentation fault` pendant l'import de `triton` (chargé par
`torch._dynamo`, lui-même tiré par un import du chemin arbitrator/TTS). Reproduction
minimale : `pytest tests/test_ambiance_manager.py tests/test_arbitrator.py` —
l'ordre compte, c'est le chargement préalable de PySide6 QtMultimedia qui rend
l'import natif de triton fatal. Chaque fichier passe **seul** ; la suite passe en
deux moitiés (`--ignore=tests/test_ambiance_manager.py` → 710 verts, puis
`test_ambiance_manager.py` seul → 5 verts).

Indépendant du code applicatif (crash dans le module natif triton, venv Python
3.14.5/Fedora). Pistes : épingler/mettre à jour triton, le désinstaller s'il ne sert
pas (dépendance transitive de torch), ou forcer l'ordre/l'isolation des tests
(pytest-forked, marqueur). À recouper avec TICKET-059 (fiabilité de la suite).

**Priorité :** moyenne — bloque la validation « grande suite » en un seul passage.

## TICKET-069 — Validation Windows sur machine réelle (reste de l'audit item 3)

**Ouvert le 2026-06-13.** Suite de l'audit statique TICKET-062 item 3
(`maintenance/TICKET-062-windows-support/`) : le code est jugé Windows-safe et les bugs de
scripts sont corrigés, mais **rien n'a été lancé sur Windows**. Ce ticket regroupe ce qui ne
peut être levé que sur une vraie machine/VM Windows. À dérouler dans l'ordre :

1. **Install des dépendances** (risque n°1). `pip install -r requirements.txt` via `run.bat`.
   ⚠ **Tester avec Python 3.11, 3.12 ou 3.13** — PAS 3.14 : `onnxruntime`/`torch`/`PySide6`
   n'ont pas toujours de wheel `cp314` Windows → l'install tenterait une compilation source et
   échouerait. **Décision à prendre** : recommander 3.11–3.13 dans le README + message `run.bat`
   (voire borne haute), et/ou borner légèrement les versions de deps (non borné = `>=` partout).
2. **Lancement de bout en bout** : `run.bat` (venv, deps, `startup_check.py`, GUI s'ouvre).
3. **1ᵉʳ téléchargement du modèle d'embedding** sur cache vierge (`all-MiniLM-L6-v2`) — le fix
   TICKET-068 (`local_files_only=True`) suppose le modèle déjà caché ; le tout 1ᵉʳ download
   (réseau + cache HF sous `%USERPROFILE%`) n'a jamais été exercé sous Windows.
4. **Audio** : `QtMultimedia` s'importe ? (éditions Windows « N » sans Media Feature Pack =
   échec possible) ; ambiances `.mp3`/`.wav` jouent ; **`.ogg` attendu muet** (Media Foundation
   ne décode pas Vorbis) → si confirmé, privilégier mp3/wav pour les assets ou documenter.
5. **Génération d'images** locale (SD WebUI/ComfyUI sur `localhost`) + backend Gemini.
6. **Un tour de jeu complet** + le Creator Studio + Aide → Diagnostic (le rapport doit être
   parlant ; vérifier qu'il signale correctement l'environnement Windows).

**Priorité :** haute (bloque l'annonce bêta côté Windows). **Prérequis : accès à un Windows**
(VM, ou testeur de confiance). Le diagnostic GUI/CLI (`tools/diagnostic.py`) est l'outil à faire
tourner en premier par un testeur pour remonter un rapport.

---

## TICKET-085 — Cache BM25 : `collection.get()` plein corpus encore exécuté au cache-hit

**Découvert le 2026-06-19** (2ᵉ passe QA Hindsight).

`axiom/memory.py::query` : même quand l'index BM25 est réutilisé (cache-hit TICKET-078), le
`self._collection.get(where=where_cond, include=["documents","metadatas"])` recharge **tout** le corpus
filtré à chaque requête (nécessaire aujourd'hui pour calculer l'empreinte d'ids ET pour le backfill des
hits lexicaux-seuls). Seul le coût dominant (tokenisation + IDF dans `build_bm25`) est caché ; la
lecture Chroma plein-corpus, elle, reste par requête.

**Piste (si jamais ça devient chaud).** Mettre aussi `corpus_docs`/`corpus_metas` en cache à côté de
l'index (clé identique), invalidés par la même empreinte — au prix d'un peu de RAM. Gain réel surtout
sur le corpus lore figé ; négligeable sur petits volumes. À ne faire que si un profilage le justifie.

**Priorité :** très basse — micro-optimisation. Le fix TICKET-078 (le vrai poste de coût) tient.

---

## TICKET-152 à 156 — Écarts entre la vision (`Mods/DOC.md`) et le code (relevés le 2026-12-24)

- **152** : fait (voir `DONE.md`).
- **154** : déplacer `main_web.py` et `web/` dans `mods/axiom.ui.web/`, puis `workers/` et les parties Qt de `core/`
  dans `mods/axiom.ui.qt/`. Déplacement mécanique, mais large.

## TICKET-161 — Livre de lore SillyTavern long écrit en anglais, joueur français (relevé le 2026-12-24)

Réglé pour les livres courts (6 000 caractères au plus) : ils sont envoyés en entier. Un livre plus long garde le filtre par
mots-clés : avec des mots anglais et un joueur français, ses entrées ne sont jamais données. Piste : traduire les mots-clés
à l'import, ou accepter les entrées proches par le sens.

## TICKET-166 — Reste après le passage des sept agents (2026-12-24)

Relecture hostile faite le 2026-12-25 : voir TICKET-169.

À essayer sur une vraie machine : Ollama / LM Studio / KoboldCpp réels ; `run.bat` (Windows) ; services Claude, OpenAI, Gemini
avec une vraie clé ; Firefox, Safari et un vrai téléphone ; une partie menée jusqu'à une fin ; l'écran de mort Hardcore.

Récit et comptes :
- une partie anglaise est passée au chinois au tour 11 (vu une fois) ;
- `Eleven_Minutes` : la stat `Proof` reste parfois à 0 malgré des indices ; `Kettle_Station` : coque réparée pas toujours notée ;
- petit modèle (mistral-small) : gain de la relecture des comptes non mesuré ;
- soins à 0 de santé en mode Normal : consigne ajoutée, non rejouée.

Interfaces :
- bureau : la colonne de gauche liste tous les personnages du monde (le web sépare les présents des autres) ; réponses des
  questions de départ saisies en liste JSON ; quelques infobulles du studio en anglais ; « tu » et « vous » mélangés dans l'aide ;
- web : lieux superposés sur la carte de Myria (pas de zoom) ; `turn_N.png` demandé à chaque tour (404) ; aide qui décrit
  l'ancien écran ; renommer, dupliquer, exporter, importer et rejouer un ancien tour jamais cliqués ;

Sauvegardes : 10 copies de secours peuvent peser 160 Mo sur une très longue partie ; messages « disque plein » et « jouée dans
une autre fenêtre » en anglais ; mémoire sémantique non reconstruite après une réécriture interrompue.

Mods : un `mod.toml` mal écrit est ignoré sans message dans l'interface ; les mods écrits par l'IA restent inégaux.

## TICKET-167 — Agent « créateur de mods » : éprouver la liberté des mods avec code (demandé par l'utilisateur le 2026-12-25)

À lancer plus tard, pas avec la relecture en cours. Un agent crée et essaie des mods avec code, pour savoir :
- à quel point on peut en créer librement et facilement (à la main avec les guides, et par une IA) ;
- quelles fonctions peuvent mettre le moteur à mal ;
- si des idées bizarres, de niche ou touche-à-tout (qui modifient le tour, le temps, l'inventaire, la mémoire, l'interface,
  les sauvegardes, plusieurs mods à la fois) posent problème, seules et ensemble, avec retour en arrière et désactivation.

## TICKET-169 — Reste après la relecture hostile du 2026-12-25

Quatre relecteurs (moteur, interfaces, joueur, mods), avec parties réelles. Le gros est corrigé (voir `Mods/CHANGELOG.md`). Il reste :

Moteur :
- montrer sous le récit ce qui a été compté, avec correction en un clic : moteur fait (`axiom/turn_changes.py`), écrans à faire
  par le compte 2 ;
- consignes plus courtes pour les petites IA locales (Myria ne tient pas dans 8 192 ; le message l'explique) ;
- même partie dans deux fenêtres, avec modification d'un ancien message ; attente de 600 s possible hors du tour ;
- réglage pour se passer de la seconde lecture des comptes ; mesure permanente de la tenue des comptes (récits piégés).

Partie :
- secrets par étapes, indices et gains définis par l'univers ; le narrateur parle parfois à la place du joueur ;
- mode Compagnon : langue en retard d'un tour ; `Mental_Models` reste vide ; `Warmth` n'atteint pas 0 ;
- mort Hardcore jouée avec une vraie IA au moteur seulement : l’écran de fin (site, bureau) reste à voir en vrai.

Interfaces :
- anglais restant : préréglages, catégories, descriptions de stats, erreurs d'import, refus d'un mod, « À propos » du site ;
- mots différents entre bureau et site ; bouton Retour du navigateur ; « Chat minimal » sans avertissement ; bulle du héros sans nom ;
- image d'essai d'un pixel dans les réglages d'illustration.

Mods :
- mod cassé visible pendant la partie ; essai montrant « après N tours, X vaut Y » ; service officiel de dé ;
- `run.bat` : fins de ligne et faux Python du Store Windows ; catalogue (plus tard, sur le serveur de l'utilisateur).

## TICKET-170 — Agent « modpacks » (demandé par l'utilisateur le 2026-12-25)

Jouer de vraies parties en changeant les mods : en retirer et en ajouter en cours de partie (tour, temps, inventaire, mémoire,
survie, chat minimal…), changer leur ordre, composer plusieurs modpacks, rouvrir une partie avec d'autres mods, revenir en
arrière avant et après un changement, partager une partie à quelqu'un qui n'a pas les mêmes mods.

## TICKET-171 — Fonctions à refaire, et pourquoi (2026-12-25)

Écrans regardés un par un et code vérifié. Bureau : voir aussi TICKET-157 (demandé en priorité par l'utilisateur).

1. **Carte** : moteur fait (`DONE.md`) : lieux découverts, durées, voyage d'un clic, rencontres. Reste l'écran, bureau et site (compte 2).
2. **Studio** : dix onglets de tableaux ; il faut connaître identifiants, priorités, « numérique / catégoriel ».
   À viser : assistant pas à pas, fiches lisibles, identifiants cachés.
3. **Règles** : puissantes mais écrites comme un programme. À viser : phrases « Quand… alors… ».
4. **Monde hors champ** : le curseur de tension n'a que deux crans réels (sous 0,5 ou au-dessus) et le joueur voit peu ce qui
   se passe ailleurs. À viser : vrai dosage, nouvelles et rumeurs visibles.
5. **Personnages** : fait (`DONE.md`, mod `axiom.relations`). Ils agissent aussi dans le dos du
   joueur (`behind.py`). Piste : ce que les personnages pensent les uns des autres.
6. **Comptes du tour** : invisibles et non corrigeables (déjà dans TICKET-169).
7. **Compagnon** : héros peu présent à l'écran, `Mental_Models` reste vide.
8. **Ambiance sonore** : curseur de volume et code présents, aucun son fourni. À compléter ou à retirer de l'écran.
9. **Mémoire par le sens** : fait (TICKET-172, voir `DONE.md`).
10. **Consignes à l'IA** : 41 000 caractères au premier tour de Myria, 68 000 en longue partie. À viser : mode court.

Mesures (un seul cœur, IA simulée, Myria, 300 tours) : 0,04 à 0,08 s par tour hors IA, 89 Mo de mémoire, partie de 1,2 Mo ;
bureau ouvert : 209 Mo, en jeu 250 Mo ; mémoire par le sens : 764 Mo de plus rien qu'au chargement des bibliothèques.

## TICKET-173 — Options activables par mod, profils (demandé par l'utilisateur le 2026-12-25)

Moteur et réglages du bureau faits (`DONE.md`). Reste :
- le site (compte 2) ;
- le créateur de mods IA déclare les options de ses mods, et propose une version modifiée d'un mod existant, à valider (compte 2) ;
- en Léger, Myria demande encore 6 000 à 8 000 tokens par tour : trop pour une IA locale réglée sur 8 192 ;
- le déplacement du joueur, que l'IA oublie de noter : seule la seconde lecture le rattrape.

**Vu dans les parties de 40 tours** (2026-12-25), à reprendre : la moitié du texte envoyé à l'IA est maintenant fixe (le monde de Myria,
les règles) ; le raccourcir encore toucherait à ce que l'auteur a écrit. Une action qui coupe une discussion (dormir) est encore ignorée environ 1 fois sur 10 avec DeepSeek.

**Restes des rapports du compte 2** (mineurs) : `mods.md` 9 (fin du filtre de flux), `modpacks.md` 6 et 8, même mod en dossier et en
`.axmod` dit « modifié » ; réglages de `map.toml` (vitesse, rencontres) absents du studio.

**Restes de la relecture hostile** (2026-12-25) : opinions à plusieurs joueurs (multijoueur gelé) ; annuler un voyage remet le lieu mais pas
l'heure ; un sac créé en y rangeant un objet n'apparaît pas dans les comptes du tour ; la liste des vieux tours corrigés à relire se perd si
l'application est fermée avant ; la copie d'un exemple ne reprend pas ses données dans une partie en cours (dit dans le guide) ; sans son mod,
une table `custom` qui n'a pas de colonne `turn_id` ne suit pas le retour en arrière.
Interfaces : un monde créé par les cinq questions avant cette correction appelle encore le joueur « Le joueur » (à renommer dans le studio).

**Ménage à décider avec l'utilisateur** (2026-12-25) : fenêtres du bureau que rien n'ouvre (`widgets/dice_box.py`, `widgets/rules_inspector.py`) ;
`docs/guides/mods.en.md`, copie de `mods.md` ; `docs/licensing_mods.md`, brouillon périmé ; `Task.md` et `Changelog.md` à la racine, arrêtés depuis longtemps ; beaucoup de clés de texte
inutilisées dans `core/locales/`. La référence de l'API reste en anglais (textes tirés du code). La page d'accueil du site
(`landing/index.html`) décrit encore l'ancien studio et marque « instable » des fonctions qui ne le sont plus.
