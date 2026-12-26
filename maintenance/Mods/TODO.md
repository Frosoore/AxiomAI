# TODO — Système de mods

> Référence : `DOC.md` (vision, garde-fous §2, feuille de route §13). **État réel détaillé et
> justification de chaque case : `ETAT_REEL.md`** (identifiants entre crochets).
> Relu contre le code et la vision le 2026-12-24. Révisé le 2026-10-16, puis le 2026-12-18 (Lot 16), après l'audit code-first « sans pitié » de la branche `mods` : les cases
> cochées alors qu'il restait des bugs réels, du code mort ou des tests sur tables vides ont été
> repassées en `[~]` avec la liste exacte des correctifs à réaliser.
> Légende : `[x]` fait et vérifié dans le code · `[~]` partiel / bug résiduel (voir sous-tâches) · `[ ]` à faire.

## Cadrage
- [x] Vision validée → `DOC.md`
- [x] Critique → `CRITIQUE.md` ; arbitrage → `ARBITRAGE.md`
- [x] Décisions D-1 → D-9 (2026-09-26)
- [x] Revue de l'implémentation (2026-10-03) + Audit code-first (2026-10-16) → `review-2026-10-03/`, `ETAT_REEL.md`

## Préalable — bugs confirmés (D-1)
- [x] TICKET-100 — ids Chroma déterministes (`chunk_id` + upsert) et rollback externe après commit SQL faits ; handlers `rewind`/`fork` déclarés dans `mod.toml` et implémentés dans `storage.py` (`axiom.rag`, `axiom.illustrations`) ; `RagService.base_dir` rendu dynamique
- [x] TICKET-101 — tour échoué/annulé : plus de message orphelin (`Session.resolve_tick` + Qt `_on_worker_error`)
- [x] TICKET-102 — un seul chemin de rewind (Qt compris), `guarded_write` sur la mémoire vivante et vérification d'époque dans `Session._maybe_auto_canonize` après l'appel LLM `canonize_story`
- [x] TICKET-103 — fork filtré au tour N (`Session_Lore`, `Fired_Scheduled_Events`) et `fork_item_instances` (`mods/axiom.inventory/storage.py`) protégé contre la fuite d'items futurs au tour 0 ou tour N
- [x] TICKET-104 — `regenerate.py` retrait du schéma de tool-call et strip JSON, injection des `prompt_sections` des mods actifs et support du format de `axiom.minimal_chat`
  - [x] Mode de jeu transmis (Lot 16, TICKET-129)
  - [x] Sections construites sur l'état d'avant le tour régénéré (TICKET-129 pt 2)
- [x] TICKET-105 — boucle de correction de l'Arbitre rétablie et persistée dans l'`Event_Log` (rembobinable) [M4]
- [x] TICKET-088 — le fork copie `Facts`/`Observations`/`Mental_Models` ; `fork_observations` filtre `obs_map` ; `Mental_Models` purge les sources mortes ; `duplicate_save` appelle `execute_external_fork` sur saves séparées
- [x] TICKET-089 (étendu) — tables runtime des mods exclues des exports définition seule (normaliser la casse dans `export_db_to_axiom`)

## Coordination (D-6)
- [x] Frosoore ne touche pas au dépôt ces prochains jours (2026-12-24, pinpanicaille)
- [x] `Multiplayer/` : gelé jusqu'à la fin de la feature mods (probablement pas terminé, à retravailler ensuite)

## Phase 0 — Assainir le moteur
- [x] 0a. Harnais golden (`axiom/testing/golden_harness.py`, `tests/test_golden_step.py`) [TICKET-112, TICKET-114] : clés de scénario alignées (`"modifiers"`, `"session_lore"`), toutes les tables runtime peuplées et mutées à T9–T10 (`Facts`, `Observations`, `Mental_Models`, `Active_Modifiers`, `Mod_KV`, `Snapshots`, `Fired_Scheduled_Events`), fork mi-partie + rewind T8 + pack/unpack `.axiomsave` diff nul, contrôle positif sur le test d'époque, comparaison insensible à la casse (Lot 7)
  - [x] Faire produire Facts/Observations/Mental_Models/Mod_KV/événements planifiés par des tours scriptés et vérifier l'imbrication d'objets (`tests/test_golden_produced.py`)
- [x] 0b. Fin de tour unique & routes Web (`axiom/session.py`, `main_web.py`, `web/app.js`) :
  - [x] Code mort de `_handle_memory_fact_mutation`, `_handle_memory_belief_mutation` et `_handle_memory_model_mutation` dans `main_web.py:356-495` désindenté hors du `except ImportError` [TICKET-121]
  - [x] Route `/api/session/inventory/move` compatible avec `dest_holder_kind` / `dest_holder_id` [TICKET-122]
- [x] 0c. Rewind unique + registre (`axiom/storage_registry.py`, `axiom/checkpoint.py`) [TICKET-088, 100, 103, 120 partiel]
- [x] 0d. Tour transactionnel + époques (`axiom/turn_batch.py`, `axiom/session.py`) : normalisation des stats via `resolve_stat_key` dans `_apply_events_to_state_cache` ; `commit_all` inclus dans le bloc `try/except` protégeant `_turn_id`
- [x] 0e. Config/schéma ouverts (`axiom/session.py`, `axiom/kernel/manifest.py`) [TICKET-113] :
  - [x] Appeler `apply_registered_mod_migrations` **après** `get_kernel_registry()` dans `Session.__init__` (Lot 1, 2026-11-21)
  - [x] Parser la section déclarative `[schema]` dans `axiom/kernel/manifest.py` (TICKET-113)
- [x] 0f. Découpage du tour — orchestration unique via `axiom.turn`, `gather_context` appelé une seule fois

## Phase 1 — Noyau
- [x] Chargeur + manifeste + résolveur [K1–K4, TICKET-118] :
  - [x] Dans `LoadState.disable` (`axiom/kernel/loader.py`), propagation en cascade de `STATE_NEXT_LAUNCH` pour les dépendants d'un mod non désactivable à chaud
  - [x] Dans `bootstrap_all_mods` (`loader.py`), promotion et chargement automatique de `axiom.minimal_chat` en repli si `axiom.turn` échoue
  - [x] Repli générique : `[ordering] fallback_for` dans `mod.toml`, plus aucun nom en dur dans le noyau (TICKET-128) → `phase-2-repli-generique/`
  - [x] Dans `resolver.py`, propagation de la cause racine (`why_unavailable`) pour les dépendances virtuelles (`provides`)
  - [x] Dans `resolver.py`, vérification de `version_satisfies` sur les dépendances virtuelles (`provides`) et correction du repli `~=1` (`api.py`)
- [x] Registre exclusif / chaîne / collecte & ordre utilisateur [K3] : `user_order` respecté pour `registry.set_mod_order`, `set_patch_mod_order` et `compute_exclusive_conflicts`
- [x] Hooks — appelés, isolation par mod fautif [K5, K6] (nettoyage de `sys.modules` sur échec d'`exec_module`)
- [x] `ModContext`, désactivation à chaud & bootstrap unique [K7, K11] : `MainWindow` utilise `get_kernel_registry()` ; route `POST /api/mods/toggle` implémentée dans `main_web.py` (refusée pendant un tour, Lot 16)
  - [x] Activation à chaud des mods de données/hooks (D-5, TICKET-134)
- [x] Stockage par politiques (`ctx.store`, table noyau `Mod_KV`, `[storage]` lu) [K9, TICKET-115]
  - [x] Politique `events` (réducteurs, DOC §10.2) : `ctx.journal` (TICKET-132)
- [x] Hooks hors tour `on_state_edited` / `on_narrative_edited` (DOC §6.1, TICKET-133)
- [x] Modpack enregistré dans la save et les exports (`.axiomsave` / `modpack.json`) [K10] : `session.modpack_warning` affiché dans `axiom/cli/play.py`, `STATE_NEXT_LAUNCH` inclus dans `get_active_modpack()` (Lot 2)
- [x] Mode sans échec [K8] : texte d'aide `--safe-mode` corrigé dans `axiom/cli/main.py:61`
- [x] CLI `axiom mods` utilisable sans UI [K13, K14]
- [x] `pluggy` évalué et écarté
- [x] Noyau neutre (ni LLM, ni JDR, ni config applicative) [K12, TICKET-111] → `phase-2-noyau-neutre/`

## Phase 2 — Features en mods officiels
- [x] Le tour entier est dans `axiom.turn` (arbitre, prompt de narration, régénération), décision du Héros dans `axiom.companion` (décision du 2026-12-24, remplace celle du 2026-10-03) [M2] → `phase-2-tour-hors-noyau/`
- [x] Étanchéité Noyau ↔ Mods [M1, TICKET-106, TICKET-119, TICKET-136] — ni import, ni table de mod dans `axiom/`
- [x] `axiom.world` — règles déplacées ; boucle de correction rétablie [M4]
- [x] `axiom.time`, `axiom.inventory`, `axiom.rag`, `axiom.living_memory`, `axiom.illustrations`, `core.stat_dynamics` — décochables un par un
- [x] `axiom.providers` effectif (slot `axiom.turn:llm_backend`) [M8, TICKET-125] : 5 drivers cloud enregistrés (`claude`, `venice`, `fireworks`, `openai`, `openrouter`) dans `ProvidersService`
- [~] UI en mods [M7, TICKET-107, TICKET-117] :
  - [x] **TICKET-117** : Élimination des 27 imports non protégés de `help_system` via `mods/axiom.ui.qt/ui/help_bridge.py`
  - [x] Utilisation de `is_mod_usable` (runtime + config) dans les 7 vues Qt et `axiom.help_system`, et cohérence `ModsDialog` (Lot 3)
  - [x] Repli par défaut `default=` sur `tr()` et ajout de `no_narrative_to_illustrate` dans les 10 fichiers de locales
  - [x] Écran Web Mod Manager (`web/index.html`, `web/app.js`, `main_web.py`) + UI d'ordre de priorité & conflits exclusifs dans Qt `ModsDialog` + corrections mode Web (`mods-ui-web-and-qt-order`)
  - [x] Serveur et pages web dans `axiom.ui.web` (2026-12-24) ; `main_web.py` n'est plus qu'un lanceur
  - [ ] `workers/` vers `axiom.ui.qt` (TICKET-154)
- [x] Mods sans code : lore, stats, règles, consignes (`phase-2-mods-sans-code/`)
  - [x] Objets, personnages, lieux, événements (TICKET-152, 2026-12-24)
- [x] Installation tous / aucun / au choix (TICKET-153, 2026-12-24)
- [x] Mod « chat minimal » `axiom.minimal_chat` (installation « tout décoché ») [M3] : respect de `step_context.auto_commit`
- [x] Emplacements du tour (`output_fields` & `prompt_sections`) [M5, M6, TICKET-123] :
  - [x] `_apply_prompt_sections` cible le vrai message user, insère system avant le bloc `~~~json`, supporte `after_lore`/`pre_history`/`post_history`
  - [x] `build_dynamic_tool_call_schema` intègre `session_lore` et conditionne `state_changes` à `axiom.world`
- [x] `community.survival` désactivé par défaut [M9]

## Phase 3 — Patches outillés
- [x] Trampolines `@patchable` (before/after/around, `ShortCircuit`) sur fonctions, from-import capturés
- [x] Secours `__code__` — fonctions simples, méthodes et closures [P1]
- [x] Refus bruyant des cibles introuvables, aucun patch inactif listé [P1, P3]
- [x] Points `@patchable` dans le moteur (`build_narrative_prompt`, `build_timekeeper_prompt`, `regenerate_variant`, `get_spatial_context`, `get_time_of_day_context`) [P2]
- [x] Gel pendant un step — réentrant [P4]
- [x] `axiom mods patches` / `axiom mod validate` — listes fiables

## Phase 4 — Création de mods
- [x] `axiom mod new` — modèles sur les hooks publics réellement déclenchés ; modèle « data » sur `ctx.store` [C2]
- [x] `axiom mod test` — joue aussi une courte partie scriptée [C3]
- [x] `axiom mod dev` (rechargement à chaud en dev)
- [x] Créateur LLM : aucune exécution avant confirmation, écriture confinée (lot C, vérifié par l'audit) [C1]
- [x] Créateur LLM dans l'application de bureau (TICKET-155)
- [ ] Essai du créateur avec une vraie IA
- [ ] Détection d'état caché en mode dev, inspecteur de prompt (TICKET-156)
- [x] Créateur LLM sorti du noyau (mod) [C4] → `axiom.mod_creator`

## Phase 5 — Store, dépendances, licence, distribution (gelée)
- [x] Vérification déclarative `[python].requires`, sans installeur (D-7)
- [~] Client de store (recherche/installation, SHA-256) [S3, S4] :
  - [x] Protection Zip Slip + staging atomique + sélection SemVer dans `axiom/kernel/store.py` et `axiom/kernel/tester.py` (Lot 3)
  - [ ] Catalogue distant publié + commande `uninstall` (gelé jusqu'à publication du store)
- [x] Licence des mods : AGPL obligatoire pour le moment (2026-12-24) [S2]
- [ ] Héberger le store sur le serveur de pinpanicaille (plus tard)
- [ ] Publier `axiomai-engine` 1.0.0 (après la fusion dans `main`)
- [x] Paquet PyPI « noyau seul » fonctionnel (`export_engine.py`) [S5] :
  - [x] Mods de base inclus à l'export (`phase-5-paquet-autonome/`) pour que `Session.take_turn()` et `resolve_llm_backend()` fonctionnent hors du repo

## Documentation [DOC1–DOC9]
- [x] Exemple de mod canonique fonctionnel et testé (`tests/test_canonical_mod_example.py`) [DOC2]
- [x] Corriger `README.md` (`universes/Myria/`, `player_name=`, placement `--safe-mode`, commandes CLI réelles, 17 mods officiels + 1 exemple, lien FR `docs/guides/mods.fr.md`, `bash test.sh`, statut Web/PyPI honnête) [DOC3, DOC4] (Lots 3 & 7)
- [x] Mettre à jour `ARCHITECTURE.md` pour refléter l'architecture actuelle (`mods/axiom.ui.qt/ui/`, `resolve_llm_backend`, `axiom/kernel/`, registre de stockage, `main_web.py`, statut PyPI S5) [DOC5] (Lots 3 & 7)
- [x] Aligner `docs/guides/mods{,.en,.fr}.md`, `AXIOM_STATUS.md`, `ETAT_REEL.md`, `TODO.md`, `PENDING.md` et `maintenance/README.md` sur la réalité du code + suites de non-régression `tests/test_audit_fixes_lot4_to_lot6.py`, `tests/test_audit_fixes_lot8_to_lot10.py`, `tests/test_audit_fixes_lot12_to_lot15.py`, `tests/test_audit_fixes_lot16.py` et `tests/test_audit_fixes_lot17_to_lot20.py` (Lots 7–20)

