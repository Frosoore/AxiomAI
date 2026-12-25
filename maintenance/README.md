# maintenance/

Ce dossier centralise le suivi de toutes les étapes de refactorisation et d'évolution du projet Axiom AI.

## Structure

Chaque étape (feature, bugfix, refacto, pilier du plan d'upgrade) reçoit son propre sous-dossier :

```
maintenance/
└── <groupe>/
    └── <nom-etape>/
        ├── TODO.md       — tâches à accomplir pour cette étape
        ├── CHANGELOG.md  — ce qui a été fait, commit par commit ou par session
        └── DOC.md        — documentation : objectif, décisions techniques, usage
```

Depuis le 2026-06-20, les étapes sont **regroupées par thème** (voir « Organisation » ci-dessous)
pour réduire le nombre de dossiers visibles à la racine. Le détail complet de chaque étape vit dans
son propre `CHANGELOG.md`/`DOC.md` ; le tableau ci-dessous n'est qu'un **index condensé**.

## Règle

Avant de commencer à coder une étape, créer son dossier (dans le bon groupe) avec les trois fichiers.
Mettre à jour TODO.md et CHANGELOG.md au fil du travail. Ne pas mélanger les étapes entre elles.

## Dev parallèle à deux

Le repo est développé **en parallèle sur deux branches** (Claude Code / Gemini CLI). La coordination
— règles de merge, fichiers chauds, qui-touche-quoi-en-ce-moment — vit dans
[`collab/`](collab/README.md). **Chaque agent lit `collab/README.md` + le `EN_COURS.md` de l'autre
dev avant de modifier `axiom/` ou un fichier partagé.**

## Organisation (groupes de dossiers)

| Groupe | Contenu |
|--------|---------|
| `phase-A/` | Phase A du plan d'upgrade : bugs bloquants/logiques, optimisations, code mort, hotfix import |
| `piliers/` | Piliers d'architecture B1–B4 (moteur headless, Universe-as-Code, portage) + Pilier 5 (temps causal) |
| `hindsight/` | Chantier mémoire moteur inspiré de Hindsight (recherche, faits, croyances, modèles mentaux, QA, lore sémantique) |
| `i18n-doc/` | Rework i18n + passage du moteur/CLI en anglais + doc Sphinx + doc intégrée à l'app |
| `beta-launch/` | Préparation bêta publique (univers par défaut, clés Fireworks, Windows, diagnostic, CI) |
| `images/` | Génération d'illustrations (SD/ComfyUI, backend Gemini, fiabilisation locale) |
| `companion/` | Mode Compagnon (rework + enrichissement du contexte) |
| `qa/` | Lots de QA post-merge / post-feature (hors Hindsight) |
| `audits/` | Audits qualité/perf moteur + app/CLI |
| `tickets/` | Tickets numérotés isolés (rework tests, state cache, saves, quotas, etc.) |
| `features/` | Features et fixes autonomes (prompts, édition de messages, wallpaper, providers cloud, packaging pip, licence…) |
| `site/` | Site vitrine / blog / page Dev updates |
| `collab/` | Coordination du dev parallèle (rulebook + EN_COURS.md par dev) — **reste à la racine** |
| `Multiplayer/` | Mode multijoueur simultané (hotseat local) — plusieurs entités joueur agissent dans le même tour, résolu en un seul tick |
| `Mods/` | Système de mods (`.axmod`) — micro-noyau + 19 mods officiels + 1 exemple (`community.survival`) ; voir `Mods/ETAT_REEL.md` pour le bilan exact |

Statut global : **tout est ✅ terminé sauf** `features/fix-json-leak-and-image-prompt` (🔄 en cours),
`Multiplayer/` (⏸️ gelé jusqu'à la fin des mods),
`i18n-doc/TICKET-057-*` (🔄 doc intégrée à enrichir), `hindsight/hindsight-mining` (📋 doc de cadrage,
sans code), `Mods/` (🔄 pas fusionné ; reste TICKET-154, 156, 157 et 159, store). Tickets ouverts/différés : voir `PENDING.md` ; tickets clos : `DONE.md`.

## Étapes (index condensé)

### phase-A/
| Sous-dossier | Statut | Description |
|--------------|--------|-------------|
| `A1-bugs-bloquants` | ✅ | Corriger les crashs latents |
| `A2-bugs-logiques` | ✅ | Corriger les comportements incorrects |
| `A3-optimisations` | ✅ | Optimisations chirurgicales (perf + logs) |
| `A4-nettoyage-code-mort` | ✅ | Suppression de code mort |
| `A5-hotfix-import-circulaire` | ✅ | Hotfix cycle d'import introduit par A3.4 (démarrage cassé) |

### piliers/
| Sous-dossier | Statut | Description |
|--------------|--------|-------------|
| `B1-pilier1-engine-headless` | ✅ | Pilier 1 — moteur extrait dans `axiom/` (zéro Qt), pilotable hors GUI, CLI `axiom play`. Packaging pip différé → TICKET-009 (clos depuis, voir `features/feature-packaging-pip`) |
| `B2-pilier2-universe-as-code` | ✅ (validé GUI 2026-06-13) | Pilier 2 — univers = arbo texte TOML/MD versionnable, `.db` = cache, saves séparées (`.axiomsave`), hot reload `axiom dev`, CLI complet, éditeur de saves |
| `B3-populate-vers-engine` | ✅ | Migration de l'authoring LLM (`Populate*`) vers `axiom/populate.py` (zéro Qt), CLI `axiom populate` ; tickets UX 028→031 livrés en chemin |
| `B4-fin-portage-moteur` | ✅ | Fin du portage : création joueur, régénération de variante, Mini-Dico, file multijoueur portés vers `axiom/` ; workers = coquilles fines |
| `pilier5_temps_causal` | ✅ (revu) | Pilier 5 — le temps comme substrat causal (Time Model, Timekeeper, Chronicler en minutes, Timeline) ; review 2026-06-07 (7 correctifs). Reste TICKET-017 |

### hindsight/
| Sous-dossier | Statut | Description |
|--------------|--------|-------------|
| `hindsight-mining` | 📋 cadrage (no code) | Doc de handoff : miner algorithmes + modèle de connaissance de Hindsight, refonte mémoire moteur en 2 modes (Léger/Vivant) |
| `hindsight-phase1-recherche` | ✅ | Phase 1 — recherche hybride (scoring modulé + BM25 + RRF + cross-encoder optionnel + focus boost) |
| `hindsight-phase2-faits` | ✅ | Phase 2 — deux modes + faits LLM (table `Facts`, `factextract`, injection arbitrator, worker, onglet GUI Mémoire) |
| `hindsight-phase3-croyances` | ✅ | Phase 3 — croyances/observations (table `Observations`, consolidateur LLM, injection hiérarchique, export) |
| `hindsight-phase4-raffinements` | ✅ | Phase 4 — missions de croyance par perso/univers (B-3) + prompt caching Gemini (opt-in/fallback) |
| `qa-hindsight-2026-06-19` | ✅ | QA Hindsight : TICKET-077→081 (consolidation bornée, cache BM25, lectures réduites, alignement fait↔id, Trend déterministe + vue GUI mémoire) |
| `hindsight-followups-073-076` | ✅ | TICKET-073 (focus persos), 074 (rewind modifiers), 075 (rewind events programmés), 076 (résidu legacy) |
| `ticket-072-lore-semantic` | ✅ | TICKET-072 — Lore Book en recherche sémantique + link expansion |
| `hindsight-mental-models` | ✅ | TICKET-082 (§7.8) — modèles mentaux (`mods/axiom.living_memory/mental_models.py` + `reflect.py`), toggle GUI, onglet browser |

### i18n-doc/
| Sous-dossier | Statut | Description |
|--------------|--------|-------------|
| `TICKET-053-i18n-rework` | ✅ (relocalisé par 054) | Rework i18n : traductions sorties du code vers TOML par langue, 10 langues complètes |
| `TICKET-054-i18n-engine-gui-split` | ✅ (validé GUI) | Le moteur ne traduit plus : tout l'i18n migré dans `core/localization.py` + `core/locales/` |
| `TICKET-055-cli-english` | ✅ | CLI `axiom` (publié dans le wheel) passé FR→EN |
| `TICKET-056-engine-english` | ✅ | Messages user-facing du moteur (exceptions, events `axiom dev`, statuts) FR→EN |
| `TICKET-057-doc-integree` | ✅ réécrite le 2026-12-25 (pages courtes, 7 tutoriels) | Doc intégrée à l'app GUI (tooltips, « explique cette page » F1, quick tour, annuaire) — structure validée, contenu trop succinct |
| `TICKET-057-enrichissement` | 🔄 passe 1 faite | Enrichissement de la doc intégrée (découpage Studio par onglet + couche de détails riches) |
| `TICKET-058-doc-sphinx` | ✅ (activer Pages) | Site de doc public de la lib (Sphinx, EN+FR, GitHub Pages) |
| `TICKET-060-help-english` | ✅ | `axiom.help` (guide REPL publié dans le wheel) FR→EN |

### beta-launch/
| Sous-dossier | Statut | Description |
|--------------|--------|-------------|
| `TICKET-062-univers-par-defaut` | ✅ (validé GUI) | Univers Myria embarqué + câblage 1ᵉʳ lancement (`core/bundled_universes.py`) |
| `TICKET-062-clefs-fireworks` | ✅ (validé GUI, ⏰ clés exp. 2026-06-30) | Onboarding zéro-config : clés Fireworks obfusquées + rotation + kill-switch |
| `TICKET-062-windows-support` | ✅ audit code | Audit/correctifs Windows-safe (run.bat, sqlite fermées, sanitisation) ; reste test machine réelle (TICKET-069) |
| `TICKET-062-outil-diagnostic` | ✅ (validé GUI) | Outil de diagnostic CLI + GUI (Aide → Diagnostic) |
| `beta-diagnostic-venv-i18n` | ✅ | Diagnostic externe ré-exécuté dans le `.venv` + i18n du rapport (57 clés ×10) |
| `myria-rules` | ✅ | Règles déterministes pour l'univers vitrine Myria (4 règles) |
| `CI-github-actions` | ✅ | CI GitHub Actions (`.github/workflows/tests.yml`, 2 lots, matrice 3.11/3.12) |

### images/
| Sous-dossier | Statut | Description |
|--------------|--------|-------------|
| `feature-image-generation` | ✅ | Génération d'images contextuelle (APIs Stable Diffusion / ComfyUI) |
| `feature-image-backend-gemini` | ✅ (validé GUI) | Backend d'images `gemini` (clé texte réutilisée, utilisable sans GPU local) |
| `image-backends-locaux` | ✅ (testé reForge) | Fiabilisation SD WebUI/ComfyUI (timeout configurable, workflow par défaut corrigé) |

### companion/
| Sous-dossier | Statut | Description |
|--------------|--------|-------------|
| `rework-companion` | ✅ | Rework intégral du mode Companion (contexte du LLM Héros, clarté narrative) |
| `upgrade-companion-mode` | ✅ | Améliorations du mode Compagnon (richesse contexte Héros + historique) |

### qa/
| Sous-dossier | Statut | Description |
|--------------|--------|-------------|
| `relecture-2026-12-24` | ✅ | Relecture hostile de tout le code et de la doc (12 relecteurs), corrigée en 5 lots : pertes de données, sécurité, écran de jeu, récit et IA, mods et outils, documentation, tests creux |
| `QA-fixes-034-042` | ✅ | QA des features récentes + correction en lot TICKET-034→042 |
| `QA-fixes-043-048` | ✅ | Correction en lot des 6 tickets QA post-merge TICKET-043→048 |
| `QA-post-merge-companion-images` | ✅ | QA post-merge Companion+images (TICKET-043→048 ouverts) |
| `QA-post-merge-pip-images` | ✅ | QA du merge packaging pip × images (merge sain, 632 tests verts) |
| `QA-test-connexion-gemini` | ✅ (validé GUI) | QA « Test Connection » Gemini → fix `IPv4FirstTransport` (IPv6 cassée vers Google) |
| `QA-ambiance-images-2026-06-13` | ✅ | QA ambiance sonore + images |
| `qa-fs-univers-saves-2026-06-21` | ✅ | QA e2e fichiers/univers/saves : fix `fired_turn_id` perdu (extract/fork) + test de garde anti-dérive schéma↔copie ; findings TICKET-087→090 |
| `fix-help-tooltips-deleted-widget` | ✅ | Fix CI 3.12 : `retranslate_tooltips` robuste aux widgets C++ détruits (`shiboken6.isValid` + purge) |
| `qa-post-17h59-2026-09-22` | ✅ | QA des 7 commits post-`cb9e56d` : GUI figé (`notify()` → eventFilter), FOREIGN KEY au 1ᵉʳ compile (Myria), CI i18n, export Hub cassé, faille canonize web ; findings → TICKET-093→098 |
| `tickets-092-098-2026-09-22` | ✅ | Traitement des tickets issus de la QA post-17h59 : XSS + durcissement serveur web, verbosité `balanced`, `materialize_state` historique (sauf inventaire), check xcb Wayland-aware, éditeur de stats temporaires web traduit, **rewind de l'inventaire** (`Inventory_Snapshots`) |

### audits/
| Sous-dossier | Statut | Description |
|--------------|--------|-------------|
| `audit-moteur-2026-06-14` | ✅ | Audit qualité/optim. moteur `axiom/` (3 bugs, 3 archi/scaling, 5 micro-opt) |
| `audit-moteur-2-2026-06-14` | ✅ | 2ᵉ passe d'audit moteur |
| `audit-app-cli-2026-06-14` | ✅ | Audit couche app GUI (`ui/`, `workers/`, `core/`) + CLI |

### tickets/
| Sous-dossier | Statut | Description |
|--------------|--------|-------------|
| `TICKET-001-rework-tests` | ✅ | Rework des tests |
| `TICKET-002-state-cache-sync` | ✅ | Synchronisation State_Cache |
| `TICKET-028-gui-saves` | ✅ | GUI saves |
| `TICKET-029-studio-fichiers` | ✅ | Studio onglet Fichiers + conversion .db plat |
| `TICKET-030-populate-uac` | ✅ | Populate ciblé + diff + canonisation in-game |
| `TICKET-031-quota-llm` | ✅ | Résilience quotas 429 |
| `TICKET-033-annulation-generation` | ✅ | Annulation des tâches en file |
| `TICKET-050-fail-fast-429` | ✅ | Fail-fast sur 429 |
| `TICKET-066-reasoning-models` | ✅ (validé GUI) | Modèles de raisonnement (gpt-oss) |
| `TICKET-068-embedding-offline-stall` | ✅ (validé GUI) | 1ᵉʳ tour figé ~90 s → `local_files_only=True` dans `axiom/memory.py` |
| `TICKET-092-fix-xcb-cursor-crash` | ✅ (clos sans test X11, décision utilisateur) | Empêcher le crash au lancement si libxcb-cursor0 est absente — rendu Wayland-aware le 2026-09-22 |
| `TICKET-108-prompt-robustesse-petits-llm` | ✅ | Robustesse petits LLM (Stheno/Gemma/KoboldCPP) : usurpation agence, macros {{char}}, doublons RAG, samplers min_p |
| `TICKET-109-samplers-dry-initiative-pnj` | ✅ | Samplers DRY (multiplier, base, breakers), température 1.12, déblocage initiative physique PNJ & formatage roman |

### features/
| Sous-dossier | Statut | Description |
|--------------|--------|-------------|
| `feature-basic-prompt` | ✅ | Zone « Basic Prompt » dans les paramètres (instructions personnalisées) |
| `feature-negative-prompt` | ✅ | Zone « Negative Prompt » (instructions négatives, ajoutées au system prompt) |
| `feature-custom-wallpaper` | ✅ | Fond d'écran personnalisé (styling QApplication, transparence glassmorphique) |
| `feature-edit-messages` | ✅ | Édition dynamique des messages d'historique (IA → patch payload+RAG ; joueur → rewind+regénération) |
| `feature-edit-start-date` | ✅ | Modifier la date de départ (jour/heure/minute) dans le créateur d'univers |
| `feature-cloud-text-providers` | ✅ (validé GUI) | Onglet Cloud : Gemini / Claude / Venice / Fireworks / OpenAI / OpenRouter |
| `feature-packaging-pip` | ✅ | Moteur pip-installable (`axiomai-engine`) sans quitter le mono-repo |
| `licence-attribution-pypi-links` | ✅ | AGPL-3.0 conservée + citation `NOTICE` + liens PyPI |
| `fix-entity-category-type` | ✅ | Fix : modifier type/catégorie d'une entité dans le Creator Studio |
| `fix-json-fence-streaming` | ✅ | Fix : masquer les blocs d'état JSON ` ```json ` (en plus de `~~~json`) en live |
| `fix-json-leak-and-image-prompt` | 🔄 en cours | Fix fuite JSON dans le chat + amélioration prompting images (négatifs + refresh) |
| `feature-universe-description` | ✅ (indexé a posteriori le 2026-09-22) | Description d'univers (compile/decompile, Hub, Studio, i18n ×10) — commit `c326aa1` ; régression export Hub corrigée par `qa-post-17h59` |
| `web-ui-continuation` | 🔄 (indexé a posteriori le 2026-09-22) | Interface web alpha (`main_web.py` + `web/`) — commits `d491365`/`4967506` ; dette sécurité TICKET-093/094 soldée le 2026-09-22 |
| `qol-creator-studio` | 🔄 en cours | Ergonomie Creator Studio : suppression ligne sur sélection colonne/cellule, clic droit contextuel, sélection automatique au clic |
| `fix-tabletop-image-button-crash` | ✅ | Fix crash clic bouton Illustration dans le chat (`_active_save_id` / worker asynchrone) |
| `feature-global-sampling-sliders` | 🔄 en cours | Contrôles UI (sliders/spinbox) Temperature, Top-P, Min-P, DRY et portée globale |
| `feature-ai-understanding-stats-setup` | ✅ | Compréhension, réception et interprétation par l'IA des informations des onglets Stats, Story Setup et Entités |
| `fix-stat-type-editing` | ✅ | Fix : modification du type de statistique (numeric / categorical) dans le Creator Studio |

### site/
| Sous-dossier | Statut | Description |
|--------------|--------|-------------|
| `site-blog` | ✅ | Blog Markdown→HTML + RSS, stylé au thème du site |
| `site-dev-page-rework` | ✅ | Refonte de la page Dev updates |
| `site-update-2026-09` | ✅ | Dev updates juillet (+ retouche août), bannière testeurs retirée, billet « Quiet, but stable » |

### Mods/
| Sous-dossier | Statut | Description |
|--------------|--------|-------------|
| `phase-0a-golden-harness` | ✅ | Harnais « Golden Step » déterministe hermétique, `ScriptedLLMBackend` et `SessionStateCanonicalizer` |
| `phase-0b-fin-de-tour` | ✅ | Unification fin de tour et assainissement UI (`take_turn`, `resolve_tick`, `_post_turn_pipeline`) |
| `phase-0c-storage-registry` | ✅ | Registre unique de persistance (`axiom/storage_registry.py`), éradication des listes manuelles |
| `phase-0d-tour-transactionnel` | ✅ | Tour transactionnel (`TurnWriteBatch`) et époques de session (`SessionEpochManager`) |
| `phase-0e-schema-ouvert-config` | ✅ | Schéma ouvert SQLite (`Mod_Schema_Versions`, suppression contrainte `difficulty`) et config extensible (`mod_settings`) |
| `phase-0f-decoupage-tour` | ✅ | Découpage modulaire du Tour (`TurnContext`, pipeline en 6 étapes de `ArbitratorEngine.process_turn`) |
| `phase-1-kernel-loader` | ✅ | Le Cœur du Chargeur de Mods (`axiom/kernel`) : manifestes, résolveur DAG, registre & isolation, ModContext |
| `phase-2-first-mod` | ✅ | Extraction du premier mod officiel (`core.stat_dynamics`), packaging `.axmod` (`axiom mod pack`), découplage moteur |
| `phase-2-world-turn` | ✅ | Extraction des mods `axiom.world` et `axiom.turn`, pipeline Fabric API, slots d'extension et découplage noyau (`Session`) |
| `phase-2-time-inventory` | ✅ | Extraction des mods `axiom.time` et `axiom.inventory`, gestion de Timeline, calendrier, conteneurs et Chronicler |
| `phase-2-memory-mods` | ✅ | Extraction des mods `axiom.rag` et `axiom.living_memory`, sous-système cognitif et persistance déclarative |
| `phase-2-providers-illustrations` | ✅ | Extraction des mods `axiom.providers` et `axiom.illustrations`, slot `axiom.providers:drivers`, hooks Universe-as-Code |
| `phase-2-ui-mods` | ✅ | Extraction des interfaces (`axiom.ui.web`, `axiom.ui.qt`, `axiom.cli`), i18n, aide & CLI safe-mode |
| `phase-3-patching` | ✅ | Système de patches outillés (`@patchable`, `__code__` swapping, sentinelle `ShortCircuit`, gel step §6.2.3, CLI) |
| `phase-4-mod-creator` | ✅ | Outillage de création (`axiom mod new`), testeur unifié (`axiom mod test`), hot-reload (`axiom mod dev`) & créateur LLM (`axiom mod generate`, Web API) |
| `phase-5-store-and-distribution` | ✅ | Store distant, intégrité SHA-256 (`axiom/kernel/store.py`), dépendances Python légères (D-7), licence AGPLv3 frontière mods (D-9, §14), PyPI headless micro-kernel 1.0.0 (D-8) |
| `phase-6-i18n-mods` | ✅ | Traduction multilingue complète des 12 mods officiels (10 langues), fallback des mods tiers & injection automatique dans le slot locales |
| `feature-sillytavern-mod` | ✅ | Extraction du bouton et de la fonction d'importation SillyTavern en mod activable/désactivable (`axiom.sillytavern`) avec i18n 10 langues |
| `feature-help-system-mod` | ✅ | Extraction du système d'infobulles et du bouton Information en mod activable/désactivable (`axiom.help_system`) avec i18n 10 langues |
| `audit-and-fix-mods-decoupling` | ✅ | Encapsulation stricte et détachement total du noyau sur l'ensemble des mods officiels (TICKET-106) |
| `verification-and-functional-audit` | ✅ | Vérification de la déconnexion complète du core, absence de code remanant et audit d'effectivité fonctionnelle de chaque mod |
| `audit-reel-2026-10-03` | ✅ audit (corrections en attente) | Vérification dans le code de tout ce qui est déclaré fait (lots A/B/C + vague non commitée) : lots A/C/B1/B2 tiennent ; « lot E » inversé (code remis dans le noyau), `[storage]`/`ctx.store` bogués, régression d'isolation (M6), suite 1 216 ✅ / 1 ❌ |
| `audit-fixes-lot1-crashs-donnees` | ✅ | Lot 1 de corrections post-audit code-first (2026-11-21) : crashs règles/modificateurs/CLI/session, BM25/RAG, canonize atomique, mental_models, fork séparé, Qt JSON/audio |
| `audit-fixes-lot2-noyau-et-tour` | ✅ | Lot 2 de corrections post-audit code-first (2026-11-22) : resolver/loader/registry/context/patcher, `minimal_chat` auto_commit, `axiom.turn`, `providers`, RAG/living, `regenerate.py` + suite de tests |
| `audit-fixes-lot3-securite-ui-ci-docs` | ✅ | Lot 3 de corrections post-audit code-first (2026-11-22) : protection Zip Slip store/testeur, SemVer, `is_mod_usable` UI Qt/help_system, `ModsDialog`, HTTP 422 Web, CI TICKET-067, documentation honnête |
| `mods-ui-web-and-qt-order` | ✅ | Ordre de priorité & conflits exclusifs dans Qt `ModsDialog`, écran Mod Manager dans le Web SPA, et audit/fix/complétion complète du mode Web |
| `audit-fixes-lot4-noyau-patcher-outils` | ✅ | Lot 4 (2026-12-05) : noyau, loader/safe-mode, patcher, validation/scaffold/dev/store/llm_creator (swap atomique, symlinks ZIP, `SlotRule`, `is_mod_usable`) |
| `audit-fixes-lot5-donnees-memoire-epoques` | ✅ | Lot 5 (2026-12-05) : gardes d'époque inter-saves, modèle d'extraction `living_memory`, migrations SQLite `SAVEPOINT`, Zip Slip `package.py`, singletons RAG/illustrations, `EventSourcer` & `regenerate.py` |
| `audit-fixes-lot6-mods-et-ui` | ✅ | Lot 6 (2026-12-05) : bugs gameplay `stat_dynamics`/`inventory`/`world`/`providers`/`help_system`, hooks `axiom.universe:*`, crashes Web 403/500 & confinement, Qt `CreatorStudioView`/`TabletopView`/`ModsDialog` |
| `audit-fixes-lot7-docs-et-tests` | ✅ | Lot 7 (2026-12-05) : harnais golden & `conftest.py` renforcés, suite `test_audit_fixes_lot4_to_lot6.py` (18/18), mise en conformité de la documentation |
| `audit-fixes-lot8-critiques` | ✅ | Lot 8 (2026-12-05) : 7 bugs critiques C1–C7 (`_ClosingConnection`/`TurnWriteBatch`/Chronicler, `core.stat_dynamics` anti-double-comptage & FK, confinement Web 403, `unpack_save` traversal, `db_tasks` `Stat_Type_Links`/`keywords`, `axiom.turn` `instruction` + exemple canonique 6/6) |
| `audit-fixes-lot9-noyau-persistance` | ✅ | Lot 9 (2026-12-05) : noyau/patcher (`_SUSPENDED_RECORDS`)/resolver/manifest/deps/registry/context/kv_store/store/CLI & persistance Phase 0 (`saves`, `events`, `dev`, `decompile`, `session`, `checkpoint`, `savestore`, `config`, `storage_registry`, `schema`, `regenerate`, `arbitrator`, `rules`) |
| `audit-fixes-lot10-mods-et-ui` | ✅ | Lot 10 (2026-12-05) : singletons unifiés, `GeminiClient`, `illustrations` ComfyUI/époque, `inventory`, `time`, `sillytavern`, `world`, `living_memory`, `cancel_next_launch`, et gardes Qt/Web UI |
| `audit-fixes-lot11-tests-ci-docs` | ✅ | Lot 11 (2026-12-05) : réparation des tests cassés/tautologiques, durcissement `conftest.py`/CI/`export_engine.py`, suite `tests/test_audit_fixes_lot8_to_lot10.py` (12/12), alignement final des docs |
| `audit-fixes-lot12-a-15` | ✅ | Lots 12–15 (2026-12-18) : crashs directs HEAD (`registry`/`savestore`/`session`/`living_memory`/`dev`/`loader`), données/oracle golden/providers (`UniversalClient` Claude+OpenAI+Gemini, `golden_harness`, `dev.py` sans SQL métier, `inventory`/`time`/`rag`), confinement Web HTTP 403 (15+ routes) + stabilité Qt/JS, noyau/importer/safe-mode/store/`packaging`, `tests/test_audit_fixes_lot12_to_lot15.py` (14/14) & 3 lots CI (1 445/1 445 ✅) |
| `audit-fixes-lot16-verification-2026-12-18` | ✅ | Lot 16 (2026-12-18) : vérification code-first des statuts (`ETAT_REEL.md`/`TODO.md` : K2, K7, K9, M1, 0a, TICKET-104 repassés partiels) + corrections TICKET-129 (pt 1), 130, 131, 135, 137 ; `tests/test_audit_fixes_lot16.py` (6/6) |
| `audit-fixes-lot17-a-20` | ✅ | Lots 17–20 (2026-12-22) : corrections post-audit code-first (TICKET-131/135/137/138/139→144) — crashs critiques, fuite FD ChromaDB, persistance/inventaire/regenerate, noyau/patcher/résolveur/mods, sécurité Web/UI Qt/golden ; `tests/test_audit_fixes_lot17_to_lot20.py` (19/19) & 3 lots CI (1 470/1 470 ✅) |
| `phase-2-tour-hors-noyau` | ✅ | Le tour sort du noyau (2026-12-24) : arbitre, prompt de narration, sections et régénération dans `mods/axiom.turn/`, hook `axiom.kernel:regenerate_step`, contrat `axiom/turn_contract.py` |
| `phase-2-repli-generique` | ✅ | Mods de secours déclarés dans `mod.toml` (`fallback_for`, 2026-12-24) : le chargeur ne nomme plus `axiom.minimal_chat` ni `turn_pipeline` (TICKET-128) |
| `bugs-regeneration-et-tests` | ✅ | TICKET-129, 138, 148, 149 (2026-12-24) : variante écrite sur l'état d'avant le tour, prose non coupée, un seul pipeline par tour, tests indépendants de leur ordre |
| `phase-2-companion` | ✅ | Le héros compagnon est un mod (`axiom.companion`, 2026-12-24), hook `axiom.kernel:collect_intents` (TICKET-145) |
| `phase-2-tables-des-mods` | ✅ | Chaque mod crée ses propres tables (2026-12-24), clé `create` de `[storage]` (TICKET-136) |
| `phase-2-noyau-neutre` | ✅ | `axiom/kernel/` ne connaît plus ni LLM ni jeu de rôle (2026-12-24) ; créateur de mods dans `axiom.mod_creator` (TICKET-111) |
| `phase-2-hooks-hors-tour` | ✅ | Les mods sont prévenus des éditions hors tour (2026-12-24), `axiom/edits.py` (TICKET-133) |
| `phase-2-activation-a-chaud` | ✅ | Activer un mod sans relancer (2026-12-24), `enable_mod_hot` (TICKET-134) |
| `phase-2-journal-des-mods` | ✅ | Événements typés et réducteurs des mods (2026-12-24), `ctx.journal` (TICKET-132) |
| `phase-2-schema-et-mods-recommandes` | ✅ | Version des données d'un mod et mods recommandés par un univers (2026-12-24, TICKET-113, TICKET-127) |
| `phase-2-onglets-qt-des-mods` | ✅ | Les onglets Qt des mods viennent des mods (2026-12-24, TICKET-124, TICKET-107, TICKET-061) |
| `phase-2-partie-de-test` | ✅ | `axiom mod test` joue une courte partie avec le mod (2026-12-24, C3) |
| `phase-2-mods-sans-code` | ✅ | Mods faits de fichiers texte : lore, stats, règles, consignes au narrateur |
| `phase-2-choix-des-mods` | ✅ | Premier lancement : tout, le minimum ou un par un ; règles sur une stat absente |
| `phase-2-relecture-nuit` | ✅ | Relecture hostile du travail du 2026-12-24 : 25 points triés |
| `phase-5-paquet-autonome` | ✅ | Le paquet pip exporté joue un tour seul (trois mods de base embarqués) |
| `phase-2-parties-produites` | ✅ | Parties de test produites par des tours ; contenants imbriqués et mémoire des textes modifiés corrigés |


