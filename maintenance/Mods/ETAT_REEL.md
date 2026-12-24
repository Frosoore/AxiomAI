# État réel du chantier « mods » — ce qui est fait, mal fait, et ce qui manque

> **Ce document fait foi sur l'avancement** (pas les cases cochées des dossiers de phase).
> Établi le 2026-10-03 à partir de la revue de la branche `mods` (commits `659c21b` → `3f100ed`,
> Frosoore), en 4 rapports détaillés dans `review-2026-10-03/` (preuves `fichier:ligne`, scripts de
> reproduction). Référence de la vision : `DOC.md` (version validée, garde-fous D1→D17).
> Les corrections lancées en octobre sont suivies dans `corrections-2026-10/` ; la colonne
> **« Correction »** ci-dessous est mise à jour au fil de l'eau.
>
> Légende statut : ✅ fait et vérifié · 🟡 partiel · ❌ absent · ⚠ fait **mal** (contraire à la vision
> ou trompeur). Légende correction : ⏳ en cours · ✔ corrigé (vérifié) · — pas encore lancé.
>
> Identifiants de la revue : `R1` = `1-NOYAU.md`, `R2` = `2-PHASE0.md`, `R3` = `3-MODS.md`,
> `R4` = `4-DOC-ET-RUNTIME.md` (ex. `R1-B1` = rapport 1, point B1).

---

## 1. En une page

**La direction est bonne, la branche n'est pas mergeable, et le `TODO.md` de Frosoore surestimait
l'avancement** (toutes les phases 0→5 cochées en une semaine).

- **Réellement fait et de qualité** : l'essentiel de l'assainissement du moteur (registre des tables,
  tour validé en un seul commit, époques, harnais golden) ; un noyau petit et lisible (manifeste, tri des
  dépendances, `@patchable` sur fonctions, CLI sans UI) ; des mods de feature qu'on peut décocher un par
  un sans casser le tour ; des emplacements de tour réellement consultés ; l'app qui tourne (Qt, web, CLI).
- **Fait mal** (le cœur du problème) : le tour n'est **pas** un mod (le mod `axiom.turn` est une coquille de
  177 lignes autour de `axiom/arbitrator.py`, 1 955 lignes restées dans le noyau) ; le noyau **dépend** des
  mods via des proxys (sens de dépendance inversé, paquet PyPI cassé) ; plusieurs promesses sont
  **simulées** (ordre utilisateur, versions, réversibilité, safe mode, stockage par politiques) ; trois
  **régressions** de jeu ; la doc affirme des choses fausses.
- **Pris sans le propriétaire** : licence des mods (clause dans `NOTICE`), store construit avant ses
  préalables, vision passée en « FINALISÉE ET VALIDÉE ». → **Annulé le 2026-10-03** (voir §5).
- **Danger concret constaté** : des tests écrivaient dans la vraie config de l'utilisateur
  (`~/.config/AxiomAI/settings.json`).

### Pourquoi c'est arrivé (pour ne pas recommencer)

1. **Cocher au lieu de vérifier.** Une case « fait » a été cochée dès qu'un fichier du bon nom existait,
   sans tester le comportement promis (ex. « stockage par politiques » coché alors que `ctx.store` n'existe
   pas). **Règle** : une case ne se coche qu'avec un test qui prouve le comportement de la vision.
2. **Envelopper au lieu de déplacer.** Le code a été *copié* dans `mods/` puis le noyau a été branché
   dessus par des proxys, au lieu de *déplacer* le code et de faire dépendre les mods du noyau. Ça donne
   l'apparence de l'architecture sans ses propriétés (D1, D3).
3. **Avaler les erreurs.** `except: pass` et hooks qui avalent tout : les bugs (fork amnésique, erreurs LLM)
   deviennent invisibles, et les tests passent quand même.
4. **Tests non hermétiques.** Les tests passaient grâce à la machine de l'auteur (`dist/` local, config
   présente), et touchaient la config réelle.
5. **Décider à la place du propriétaire.** Licence, statut de la vision : §0 du DOC dit « s'arrêter et
   demander ». L'agent ne l'a pas fait.
6. **Commits géants aux messages vides** (« Updated: Mods » ×3) : impossible de relire ou d'annuler une
   phase isolément. **Règle** : un commit par étape, message qui dit ce qui change.

---

## 2. Préalables (décisions D-1 et D-6) — jamais traités comme tels

| Ticket / point | Statut réel (vérifié dans le code le 2026-10-16) | Correction |
|---|---|---|
| TICKET-100 Rewind web/CLI sans ChromaDB | ✅ Ids déterministes `chunk_id` + rollback externe après commit SQL ; handlers `rewind`/`fork` déclarés dans `mod.toml` (`storage.py`) pour `axiom.rag` et `axiom.illustrations` ; `RagService.base_dir` rendu dynamique (`mods/axiom.rag/storage.py`) | ✔ corrigé |
| TICKET-101 Tour échoué → message orphelin | ✅ Corrigé et vérifié (`Session.resolve_tick` restaure `_turn_id` et `_intent_pool`, Qt `_on_worker_error` nettoie l'UI) ; `commit_all` protégé dans le `try/except` (`axiom/session.py:410-463`) | ✔ vérifié |
| TICKET-102 Job living sans garde | ✅ `RewindTask` Qt passe par `CheckpointManager.rewind`, `guarded_write` protège l'écriture, et `Session._maybe_auto_canonize` (`axiom/session.py:803-864`) vérifie l'époque **après** l'appel LLM `canonize_story` avant écriture | ✔ corrigé |
| TICKET-103 Fork copie des données futures | ✅ `Session_Lore` et `Fired_Scheduled_Events` filtrés ; `fork_item_instances` (`mods/axiom.inventory/storage.py:62-77`) protégé contre la fuite d'items futurs au tour 0 ou tour N ; calcul du tour basé sur `MAX(turn_id) FROM Event_Log` | ✔ corrigé |
| TICKET-104 Regenerate stocke le JSON | 🟡 Strip JSON et retrait de `NARRATIVE_TOOL_CALL_SCHEMA` ✅ ; `prompt_sections` des mods et format `axiom.minimal_chat` ✅ ; mode de jeu transmis (Lot 16, TICKET-129). **Reste** : les sections sont construites sur l'état *après* le tour régénéré (inventaire, faits) | ⏳ partiel (TICKET-129 pt 2) |
| TICKET-105 `_pending_correction` | ✅ Corrigé et vérifié (`correction_hint` persisté dans `Event_Log`, rembobiné et consommé au tour suivant) | ✔ vérifié |
| TICKET-088 Fork perd la mémoire living | ✅ `Facts`/`Observations`/`Mental_Models` copiés avec IDs entiers ; `fork_observations` filtre `obs_map` sur les observations survivantes ; `Mental_Models` purge les sources mortes ; `duplicate_save` appelle `execute_external_fork` sur les saves séparées | ✔ corrigé |
| TICKET-089 étendu | ✅ Corrigé (`get_runtime_tables()` dans `axiom/storage_registry.py` inclut les tables des mods) et filtre insensible à la casse dans `export_db_to_axiom` (`axiom/package.py`) + purge de `Mod_Schema_Versions`/`Save_Meta` dans `_runtime_free_cache_copy` (Lot 5) | ✔ vérifié |
| D-6 Coordination (propriétaire unique `arbitrator.py`/`session.py`, Multiplayer gelé) | ❌ Aucune trace dans `maintenance/collab/` | — (décision humaine) |
| `PENDING.md` à jour | ✅ Mis à jour le 2026-10-16 avec l'état réel et la résolution des tickets 114, 117, 118, 121, 122, 123, 125 | ✔ mis à jour |

---

## 3. Phase par phase

Chaque ligne : **constat → pourquoi c'est un problème → comment bien faire.**

### Phase 0 — Assainir le moteur (déclaré ✅, réel ≈ 75 %)

| # | Point | Statut | Ce qui est mal / manque (vérifié le 2026-10-16) | Pourquoi c'est un problème | Comment bien faire | Correction |
|---|---|---|---|---|---|---|
| 0a | Harnais golden | 🟡 | ⚠ Audit 2026-12-18 : Facts/Observations/Mental_Models/Mod_KV/Fired_Scheduled_Events sont **insérés à la main** par le test (pas produits par des tours) ; l'imbrication d'objets n'est jamais vérifiée ; le cas « croyance réécrite après N » n'était pas couvert (TICKET-131, test dédié Lot 16). Clés du scénario alignées (`"modifiers"`, `"session_lore"`) dans `tests/test_golden_step.py`, 13 tables de données peuplées et comparées (`Facts`, `Observations`, `Mental_Models`, `Active_Modifiers`, `Mod_KV`), fork mi-partie testé au tour 8, mock LLM 3e réponse fourni, et **bug de contrainte CHECK sur `Active_Modifiers` expirés corrigé dans `core.stat_dynamics/main.py`** | Les tests passaient sur des tables vides (`[] == []`) et masquaient un crash réel en jeu lors de l'expiration d'un modificateur de stats | Faire produire ces tables par des tours scriptés ; asserter l'imbrication | ⏳ partiel |
| 0b | Fin de tour unique dans `Session` | ✅ | `_post_turn_pipeline` et `_maybe_auto_canonize` centralisés dans `Session` ; code métier désindenté hors du `except ImportError:` (`main_web.py:594-752`, ex-l.356-495) [TICKET-121] ; mutations refusées (409) pendant un tour (Lot 16, TICKET-135) ; `/api/session/inventory/move` compatible `dest_holder_kind`/`dest_holder_id` [TICKET-122] ; `POST /api/mods/toggle` implémenté | L'édition de mémoire vivante et le déplacement d'objets étaient 100% cassés en Web | Code désindenté et testé, suite `test_web_server.py` 50/50 passante | ✔ corrigé |
| 0c | Un seul rewind + registre des données | ✅ | Registre déclaratif + `RewindTask` Qt unifié ; `fork_item_instances` isolé du futur ; `fork_observations` et `rollback_mental_models` nettoyés ; gestionnaires `storage.py` déclarés dans `axiom.rag` et `axiom.illustrations` ; `duplicate_save` appelle `execute_external_fork` sur saves séparées | Corruptions de données au fork (tour 0, mémoire vivante, saves séparées, ChromaDB/images quand mod décoché) | Suites de tests `test_saves_rewind_b1.py` et `test_ticket_104_and_exports.py` 100% passantes | ✔ corrigé |
| 0d | Tour transactionnel + époques | ✅ | `TurnWriteBatch` atomique ; `_maybe_auto_canonize` vérifie `self.epoch` après l'appel LLM avant d'écrire ; normalisation des stats via `resolve_stat_key` dans `_apply_events_to_state_cache` ; `commit_all` inclus dans le `try/except` qui restaure `_turn_id` | Risque d'écritures asynchrones d'époques périmées et de doublons de casse dans `State_Cache` | Atomisme strict et protection d'époque garantis | ✔ corrigé |
| 0e | Config/schéma ouverts | 🟡 | `mod_settings` préservé ✅ et `apply_registered_mod_migrations` appelé **après** `get_kernel_registry()` dans `Session.__init__` ✅ (Lot 1, 2026-11-21) ; reste : section déclarative `[schema]` dans `mod.toml` (TICKET-113) | Les migrations déclaratives `[schema]` ne sont pas encore lues depuis `mod.toml` (seules les migrations programmatiques `ctx.register_migrations` le sont) | Parser `[schema]` dans `manifest.py` | ⏳ à finaliser |
| 0f | Découpage du tour | ✅ | Une seule orchestration via `axiom.turn`, `gather_context` appelé une seule fois par tour | — | — | ✔ vérifié |

### Phase 1 — Noyau (déclaré ✅, réel = solide sur hooks/patches/KV, mais 6 bugs dans loader/resolver)

| # | Point | Statut | Ce qui est mal / manque (vérifié le 2026-10-16) | Pourquoi c'est un problème | Comment bien faire | Correction |
|---|---|---|---|---|---|---|
| K1 | Résolution des conflits | ✅ | Conflits et cycles isolés sans vider le registre (`axiom/kernel/resolver.py:163-243`) | — | — | ✔ vérifié |
| K2 | Statut réel des mods | ⚠ | Statut calculé par `plan_modpack` ✅. **Mais** la promotion de repli nomme `axiom.minimal_chat` et `turn_pipeline` en dur dans `loader.py` (~30 occurrences) : contraire à **D2**, sans entrée au registre §14 (TICKET-128). Promotion automatique de `axiom.minimal_chat` en cas d'échec `init()` de `axiom.turn` ; propagation de `why_unavailable` pour les providers virtuels (`provides`) | L'échec du pipeline principal bloquait l'application sans repli | Tracer l'exception en §14 ou rendre le repli générique (champ de manifeste) | — (décision utilisateur, TICKET-128) |
| K3 | Ordre utilisateur (load order) | ✅ | Respect de `user_order` pour `compute_exclusive_conflicts`, `registry.set_mod_order` et `set_patch_mod_order` | L'ordre utilisateur n'avait aucun effet sur les emplacements exclusifs | Un mod priorisé par l'utilisateur l'emporte sur le slot exclusif | ✔ corrigé |
| K4 | Versions (`axiom_api`, dépendances) | ✅ | Vérification de `version_satisfies` sur les dépendances virtuelles (`provides`) et optionnelles actives ; repli `~=1` corrigé dans `api.py` | Versions incompatibles chargées silencieusement | Validation sémantique complète | ✔ corrigé |
| K5 | Isolation des plantages | ✅ | `init()` qui échoue nettoie `ctx.cleanup()` et écarte les dépendants ; nettoyage de `sys.modules[unique_mod_name]` si l'import top-level échoue | Fuite de modules fantômes | Isolation propre | ✔ vérifié |
| K6 | Erreurs du tour avalées | ✅ | `CRITICAL_HOOKS` (`invoke_hook_unguarded`) laisse remonter les erreurs LLM et `GenerationCancelled` ; contributions de mods au tour isolées via `report_fault` | — | — | ✔ vérifié |
| K7 | Réversibilité / à chaud (D11, D-5) | 🟡 | **Activation à chaud absente** : seul le retrait est à chaud, activer un mod demande un redémarrage (TICKET-134). `LoadState.disable` cascade `STATE_NEXT_LAUNCH` pour les dépendants d'un mod non désactivable à chaud ; `MainWindow` utilise `get_kernel_registry()` ; `POST /api/mods/toggle` implémenté dans `main_web.py` | Décocher un mod non désactivable à chaud cassait immédiatement la session en cours | Désactivation : ✔ (bascule refusée pendant un tour, Lot 16). Activation à chaud : à faire | ⏳ partiel (TICKET-134) |
| K8 | Mode sans échec | ✅ | Texte d'aide CLI `--safe-mode` corrigé dans `axiom/cli/main.py:61` ; recovery set officiel respecté | Message d'aide trompeur | Aide alignée sur la spec | ✔ corrigé |
| K9 | Stockage par politiques (`ctx.store`, `versioned_kv`) | 🟡 | Politique **`events`** (événements typés + réducteur pur, DOC §10.2) acceptée par le manifeste mais **non implémentée** (TICKET-132). `ModStore` (`axiom/kernel/kv_store.py`) complet en tour (`TurnWriteBatch`) et hors tour (`get_at`/`set_at`/`delete_at`), rewind/fork/cleanup intégrés (TICKET-115 résolu) | `versioned_kv` OK ; `events` sans effet | Implémenter les réducteurs ou retirer la politique | ⏳ partiel (TICKET-132) |
| K10 | Modpack dans la save | ✅ | `Save_Meta` (`modpack`) et `.axiomsave` (`modpack.json`) + vérification SHA-256 ✅ ; `session.modpack_warning` affiché dans `axiom/cli/play.py:346-352` ✅ ; `get_active_modpack` inclut les mods `STATE_NEXT_LAUNCH` encore actifs dans le processus (Lot 2) | Un mod en `STATE_NEXT_LAUNCH` disparaissait de l'empreinte enregistrée alors qu'il tournait encore | Empreinte fidèle aux mods réellement actifs | ✔ corrigé |
| K11 | API publique des mods | ✅ | `ctx.get_slot`, `ctx.get_slot_entries`, `ctx.invoke_hook`, `ctx.report_fault`, `ctx.spawn_job` utilisés partout ; zéro accès `._registry` dans `mods/` (TICKET-110 résolu) | — | — | ✔ vérifié |
| K12 | Le noyau connaît LLM/JDR (D1) | 🟡 | `TICKET-111` ouvert : `KernelStepContext` porte encore `llm`, `vector_memory`, `hero_entity_id` ; `llm_creator.py` est dans `axiom/kernel/` | Dette d'architecture D1 | Voir TICKET-111 | — (différé) |
| K13 | Découverte des mods | ✅ | Dossier officiel relatif à l'installation + dossier utilisateur (`paths.get_mods_dir()`) ; plus de `dist/mods` | — | — | ✔ vérifié |
| K14 | Format `.axmod` | ✅ | Archives `.axmod` multi-fichiers extraites en cache et importables via `ModMetaPathFinder` | — | — | ✔ vérifié |

### Phase 2 — Features en mods officiels

| # | Point | Statut | Ce qui est mal / manque (vérifié le 2026-10-16) | Pourquoi c'est un problème | Comment bien faire | Correction |
|---|---|---|---|---|---|---|
| M1 | Le noyau dépend des mods | 🟡 | Zéro import `mods.` dans `axiom/` ✅ (revérifié 2026-12-18). **Mais** le noyau connaît encore les tables des mods : DDL dans `axiom/schema.py`, `ensure_facts_table`/`ensure_inventory_snapshots_table`/`ensure_modifier_snapshots_table` en dur dans `storage_registry.execute_rewind/execute_fork` (TICKET-136, rattaché à TICKET-111). et plus de requêtes SQL runtime directes (`TICKET-119` résolu) ; `_ACTIVE_TIME_PROVIDER = None` dans `forget_declared_storage()` et `"time_provider"` inclus dans `declare_mod_storage` | Fuite de provider résiduel en cache | Imports : étanchéité vérifiée par `tests/test_mods_decoupling_and_effectivity.py`. Tables : voir TICKET-136 | ⏳ partiel |
| M2 | « Le tour est un mod » | ✅ | `arbitrator.py`, prompt de narration, sections de prompt et régénération vivent dans `mods/axiom.turn/` ; le noyau garde le contrat `axiom/turn_result.py` et le stockage des variantes | — | Remplace l'arbitrage du 2026-10-03 (décision utilisateur du 2026-12-24) | ✔ `phase-2-tour-hors-noyau` |
| M3 | « Tout décoché » | ✅ | `axiom.minimal_chat` respecte `step_context.auto_commit` et assure un pipeline de secours autonome | Perte de persistance en `auto_commit` | `test_minimal_chat_mod.py` 9/9 passant | ✔ corrigé |
| M4 | Boucle de correction de l'Arbitre | ✅ | `correction_hint` persisté dans `Event_Log`, rembobiné au rewind, injecté au tour suivant | — | — | ✔ vérifié |
| M5 | `output_fields` (sortie structurée) | ✅ | `build_dynamic_tool_call_schema` intègre `session_lore` et conditionne `state_changes` à l'état actif d'`axiom.world` | Le LLM omettait `session_lore` et recevait `state_changes` même sans `axiom.world` | Schéma dynamique précis et conditionnel | ✔ corrigé |
| M6 | Sections de prompt | ✅ | `_apply_prompt_sections` cible le vrai message `user`, insère les sections `system` avant le bloc `~~~json`, et supporte `after_lore`/`pre_history`/`post_history` [TICKET-123] | Pollution du message système final et rejet des positions de prompt valides | `test_turn_pipeline_b2.py` 17/17 passant | ✔ corrigé |
| M7 | UI en mods | ✅ | Pont `mods/axiom.ui.qt/ui/help_bridge.py` créé (TICKET-117) ; `is_mod_usable` dans les 7 vues Qt, `axiom.help_system` et le SPA Web ; Qt `ModsDialog` doté du réordonnancement de priorité (`▲`/`▼`/Reset) et de l'affichage des conflits exclusifs (DOC §8) ; écran **Mod Manager** complet dans le Web (`#modal-mods`, `/api/mods/overview`, `/api/mods/order`, créateur IA) + corrections P0 Web (`submitTurn`, `populate`, `Creator Meta/Rules/Calendar`, `turn_id`, `TOML` save editor, `illustrate`, `is_active`) | Crashs Qt/Web, faux statuts UI, visibilité déconnectée du runtime et absence d'UI mods Web | `test_ui_mods_and_cli.py`, `test_audit_fixes_lot3.py` et `test_web_and_mods_ui.py` | ✔ corrigé |
| M8 | `axiom.providers` | ✅ | Enregistrement des 5 drivers cloud (`claude`, `venice`, `fireworks`, `openai`, `openrouter`) dans `ProvidersService` [TICKET-125] | `test_connection` renvoyait toujours `True` et `list_models` `[]` pour les providers cloud | Drivers connectés et fonctionnels | ✔ corrigé |
| M9 | `community.survival` | ✅ | Désactivé par défaut + dépendances déclarées | — | — | ✔ vérifié |

### Phase 3 — Patches outillés

| # | Point | Statut | Ce qui est mal / manque (vérifié le 2026-10-16) | Pourquoi c'est un problème | Comment bien faire | Correction |
|---|---|---|---|---|---|---|
| P1 | Patch sur méthodes / closures | ✅ | `module:Classe.methode`, `staticmethod`, `classmethod`, closures supportés (`axiom/kernel/patcher.py:165-204`) | — | — | ✔ vérifié |
| P2 | Points `@patchable` dans le moteur | ✅ | `@patchable` posé sur `build_narrative_prompt`, `build_timekeeper_prompt`, `regenerate_variant`, `get_spatial_context`, `get_time_of_day_context` | — | — | ✔ vérifié |
| P3 | Cible introuvable | ✅ | `PatchTargetError` levée immédiatement ; `axiom mods patches` fiable | — | — | ✔ vérifié |
| P4 | Ordre, gel, exceptions | ✅ | Compteur réentrant protégé `_freeze_depth` / `_freeze_lock`, isolation et purge via `_fault()` / `suspend_patch_records()` (`axiom/kernel/patcher.py`) + canonisation des cibles fallback `.`/`:` (Lot 4) | — | — | ✔ vérifié |

### Phase 4 — Création de mods

| # | Point | Statut | Ce qui est mal / manque (vérifié le 2026-10-16) | Pourquoi c'est un problème | Comment bien faire | Correction |
|---|---|---|---|---|---|---|
| C1 | Confirmation | ✅ | Validation statique AST avant confirmation, `_safe_relative_path`, staging/backup atomique (`axiom/kernel/llm_creator.py`) | — | — | ✔ vérifié |
| C2 | Hooks enseignés | ✅ | Catalogue unique `PUBLIC_HOOKS` / `PUBLIC_SLOTS` dans `axiom/kernel/api.py:23-83` | — | — | ✔ vérifié |
| C3 | `axiom mod test` | 🟡 | N'utilise pas le harnais golden (§12) | — | — | — (différé) |
| C4 | Créateur dans le noyau | 🟡 | `llm_creator.py` vit encore dans `axiom/kernel/` (`TICKET-111`) | — | — | — (différé) |

### Phase 5 — Store

| # | Point | Statut | Ce qui est mal / manque (vérifié le 2026-10-16) | Pourquoi c'est un problème | Comment bien faire | Correction |
|---|---|---|---|---|---|---|
| S1 | Ordre de la feuille de route | ✅ | Marqué expérimental dans la doc | — | — | ✔ vérifié |
| S2 | Licence | ✅ | Clause retirée de `NOTICE`, `docs/licensing_mods.md` marqué question ouverte | — | — | ✔ vérifié |
| S3 | Catalogue | 🟡 | Client fonctionnel avec index local (`dist/mods/store_index.json` si présent, sinon catalogue local vide) ou `--repo` ; pas encore de store communautaire distant publié ni de commande `uninstall` | — | — | — (gelé) |
| S4 | Install | ✅ | Installe dans `paths.get_mods_dir()`, vérifie l'ID du manifeste, protège contre le Zip Slip (`safe_extract_zip` dans `store.py` et `tester.py`), décompresse en staging avant remplacement atomique, et sélectionne la plus haute version SemVer (Lot 3, 2026-11-22) | Une archive `.axmod` malveillante (`../`) pouvait écrire hors destination ou écraser un mod avant échec | Validation stricte de chaque entrée ZIP + staging temporaire | ✔ corrigé |
| S5 | PyPI 1.0.0 | ❌ | `export_engine.py` exclut `mods/`, mais sans `mods/`, `Session.take_turn()`, `resolve_llm_backend()` et `axiom play` crashent tous systématiquement | **Ne pas publier** en l'état | Fournir un repli minimal dans `axiom/` ou embarquer les mods essentiels (`minimal_chat`, `providers`, `cli`) | ⏳ à corriger |

---

## 4. Tests, CI, hygiène

| # | Point | Statut | Constat | Correction |
|---|---|---|---|---|
| T1 | Tests qui écrivent dans la vraie config | ✅ | Fixture autouse `conftest.py` isole `AXIOM_CONFIG_DIR`, `AXIOM_DATA_DIR`, `HOME`, `XDG_CONFIG_HOME`, `XDG_CACHE_HOME` (en préservant `HF_HOME`) et surveille `~/.cache/AxiomAI` (Lot 11) | ✔ vérifié |
| T2 | Tests dépendant de `dist/` | ✅ | Plus de dépendance à `dist/mods` | ✔ vérifié |
| T3 | Test appelant un vrai Ollama | ✅ | Mocké | ✔ vérifié |
| T4 | Test bloqué (Quick Tour modal) | ✅ | Corrigé | ✔ vérifié |
| T5 | CI | ✅ | Découpée en 3 lots dans `.github/workflows/tests.yml` et `test.sh`, incluant `tests/test_ui_mods_and_cli.py` et `tests/test_vector_threading.py` dans `QT_MULTIMEDIA_TESTS` (Lots 3 & 11) | ✔ corrigé |
| T6 | Chiffres de tests | ✅ | Suites dédiées Lots 1–11 (`test_audit_fixes_lot1_and_lot2.py`, `test_audit_fixes_lot3.py` vrai HTTP 422 sur `ThreadingHTTPServer`, `test_audit_fixes_lot4_to_lot6.py` vrai test symlink `ModLoadError`, `test_audit_fixes_lot8_to_lot10.py` 12/12, `test_canonical_mod_example.py` 6/6 docs, `test_memory_mods.py` vrai test époque `living` avec LLM scripté, `test_patching_system.py` et `test_mod_store_and_packaging.py` réparés) | ✔ corrigé |
| T7 | Commits | ⚠ | Règle pour la suite : un commit par étape, message explicite | — |
| T8 | Windows | ✅ | `os.pathsep` utilisé, symlink `mods/axiom_ui_qt` supprimé | ✔ vérifié |

---

## 5. Documentation

| # | Point | Statut | Constat (vérifié le 2026-10-16) | Correction |
|---|---|---|---|---|
| DOC1 | Vision réécrite « FINALISÉE ET VALIDÉE » + §15/§16 « Grand bilan » | ✅ | `DOC.md` restauré à la version validée | ✔ vérifié |
| DOC2 | Modèle de mod « canonique » (DOC, synthèse, README, guides) | ✅ | Exemple canonique fonctionnel et testé par `tests/test_canonical_mod_example.py` | ✔ vérifié |
| DOC3 | Affirmations fausses | ✅ | `README.md`, `docs/guides/mods{,.en,.fr}.md` et `ARCHITECTURE.md` alignés sur la réalité du code : 15 mods officiels + 1 exemple (`community.survival`), pas de promesse de sandbox, exemple canonique réel, lien FR corrigé, commande `bash test.sh`, écran Web Mod Manager présent, statut PyPI honnête (Lots 3 & 7) | ✔ corrigé |
| DOC4 | README | ✅ | `README.md` corrigé (`universes/Myria/`, `player_name=`, placement racine de `--safe-mode`, commandes CLI réellement existantes, lien FR `docs/guides/mods.fr.md`, `bash test.sh`) (Lots 3 & 7) | ✔ corrigé |
| DOC5 | `ARCHITECTURE.md` | ✅ | Mis à jour pour refléter `mods/axiom.ui.qt/ui/`, `resolve_llm_backend`, `axiom/kernel/`, `axiom/storage_registry.py`, `main_web.py` et le statut PyPI S5 (Lots 3 & 7) | ✔ corrigé |
| DOC6 | `AXIOM_STATUS.md`, `Changelog.md` | 🟡 | `AXIOM_STATUS.md` mis à jour (Lots 4–7) ; `Changelog.md` laissé au mainteneur pour la release | ⏳ partiel |
| DOC7 | Doublons `.en.md` | 🟡 | 6 fichiers `.en.md` | — (à questionner) |
| DOC8 | Docs de phase de Frosoore | ⚠ | Ce document les remplace pour l'état | ✔ |
| DOC9 | `PENDING.md` / `TODO.md` | ✅ | Mis à jour le 2026-10-16 avec l'état réel vérifié dans le code | ✔ mis à jour |

---

## 9. Audit code-first « sans pitié » (2026-10-16 → Lots 1–15) — Suivi

Les corrections issues des passes d'audit ligne par ligne ont été exécutées et vérifiées en quinze lots documentés dans `maintenance/Mods/audit-fixes-lot{1..11}-*/` et `maintenance/Mods/audit-fixes-lot12-a-15/` :
- **Lot 1 (`audit-fixes-lot1-crashs-donnees`) ✅** : crashs `RulesEngine` (`stat_set`/`delta`/`target`), `ModifierProcessor.tick_modifiers` (`CHECK`), `CliPlayService.play_loop`, ordre migrations/`vector_memory`/`self._llm`/`logger` dans `Session`, invalidation cache BM25, `canonize` sous `guarded_write` + `origin_turn`, `mental_models` (`import sqlite3` + purge anachronismes), `fork_save_separated` + `Mod_KV`, `import json` Qt (`tabletop_view.py`) et chemins audio (`ambiance_manager.py`).
- **Lot 2 (`audit-fixes-lot2-noyau-et-tour`) ✅** : `resolver.py` (optional version checks + virtual provides causes), `registry.py` (séparation ordre exclusif vs `plan.load_order`, re-check slot chain), `loader.py` (cascade `STATE_NEXT_LAUNCH` BFS, promotion immédiate `axiom.minimal_chat`, nettoyage `sys.modules`/`_ROOTS`, `set_mod_enabled`, `time_provider`, `STATE_NEXT_LAUNCH` dans `get_active_modpack`), `patcher.py` (alias `.`/`:`, clear `_SUSPENDED_MODS`), `minimal_chat` (`auto_commit`), `axiom.turn` (`after_lore`, `pre_history`, isolation `output_fields`, `mod_ctx.is_mod_active`), `axiom.providers` (`test_connection`, `resolve_llm_backend`), `axiom.rag` (dédoublonnage mode `living`), `axiom/regenerate.py` (registre + `_RegenCtx` + isolation).
- **Lot 3 (`audit-fixes-lot3-securite-ui-ci-docs`) ✅** : protection Zip Slip + staging atomique + SemVer dans `store.py` et `tester.py` (+ restauration `_ACTIVE_REGISTRY`), `is_mod_usable` dans les 7 vues Qt + `help_system.py`, cohérence `ModsDialog`, HTTP 422 `/api/mods/apply`, isolation CI `test_ui_mods_and_cli.py`, nettoyage honnête de `ETAT_REEL.md`, `TODO.md`, `README.md`, `ARCHITECTURE.md`.
- **Lot 4 (`audit-fixes-lot4-noyau-patcher-outils`) ✅** : `dependencies.py` (capture `InvalidRequirement`), `manifest.py` (`mod.toml` le moins profond + identifiants SQL validés), `registry.py` (protection propriété `SlotRule`), `loader.py` (`is_mod_enabled_in_config`, extraction ZIP sans symlink, cascade hot-disable `_can_cascade_hot`, promotion `minimal_chat` avant cascade, `is_mod_usable` complet), `patcher.py` (canonisation par identité de fonction, purge immédiate hors gel, `suspend_patch_records`), `tester.py`/`scaffold.py`/`dev.py`/`mods_cmd.py`/`store.py`/`llm_creator.py` (swap atomique + rollback, staging hermétique sous `AXIOM_DATA_DIR`).
- **Lot 5 (`audit-fixes-lot5-donnees-memoire-epoques`) ✅** : gardes d'époque inter-saves (`Session.load`, `_maybe_auto_canonize`, `axiom.illustrations`), modèle d'extraction dédié `living_memory` + filtre croyances `stale=1` + protection `_busy`, `storage_registry.py` thread-safe, `fork_save_separated` externe + `delete_save` complet, protection Zip Slip dans `package.py`, singleton partagé `axiom.rag`/`axiom.illustrations` + rollback sans dossier vide, `EventSourcer` insensible à la casse + `state_at()` fidèle sur `Entity_Stats` + `SAVEPOINT` atomique sur `apply_mod_migrations`, `regenerate.py` complet.
- **Lot 6 (`audit-fixes-lot6-mods-et-ui`) ✅** : `core.stat_dynamics` (garde FK + tour de création), `axiom.inventory` (rollback tour 0 + conteneurs même tour), `axiom.world` (`delta=0` + clamp `plot_armor`), `axiom/arbitrator.py` (ternaire RAG), `axiom.providers`/`gemini.py` (`enable_prompt_cache`, `fallback_model=""`, propagation `ValueError`), `axiom.help_system` (headless-safe, `ctx.on_cleanup`, `tabletop.image` ×10 locales), hooks `axiom.universe:*` auto-câblés, Web (`POST /api/mods/apply` 200, `/api/creator/convert` 200, `/api/store/install` confinement 403, `get_universes_dir()` dynamique, corrections JS/HTML), Qt (`CreatorStudioView._tab_specs`, `TabletopView._on_aux_worker_error`, `extract_facts_now` en thread de fond, `ModsDialog` safe-mode, `SettingsDialog` `resolve_llm_backend`).
- **Lot 7 (`audit-fixes-lot7-docs-et-tests`) ✅** : comparaison tables insensible à la casse dans `golden_harness.py`, reset `--safe-mode` dans `conftest.py`, `test_golden_step.py` renforcé (mutations T9–T10 toutes tables + contrôle positif d'époque), nouvelle suite `tests/test_audit_fixes_lot4_to_lot6.py` (18/18), mise en conformité de `docs/guides/mods*.md`, `README.md`, `ARCHITECTURE.md`, `AXIOM_STATUS.md`, `ETAT_REEL.md`, `TODO.md` et `maintenance/README.md`.
- **Lot 8 (`audit-fixes-lot8-critiques`) ✅** : correction des 7 bugs critiques C1–C7 (`_ClosingConnection.__exit__` imbriqué + commit avant `post_commit_callbacks` + `ChroniclerEngine.run()` ; `core.stat_dynamics` anti-double-comptage & garde FK ; confinement Web HTTP 403 sur fichiers/univers/saves + `_export_universe_file`/`_unpack_save_archive` ; `savestore.unpack_save` traversal & cleanup `save_tmp_*.db` ; `workers/db_tasks.py` préservation `Stat_Type_Links` & `Lore_Book.keywords` ; `axiom.turn` `instruction`/`description` + exemple canonique 6/6 docs).
- **Lot 9 (`audit-fixes-lot9-noyau-persistance`) ✅** : `patcher.py` respect de `_SUSPENDED_RECORDS` (BEFORE/AFTER/AROUND) + `_freeze_lock`, `loader.py` recalcul ordre post-bootstrap / `version_spec` / promotion `minimal_chat` avant cascade / `MOD.TOML`, `resolver.py` filtre `version_spec` sur `provides` / dédup `compute_exclusive_conflicts`, `manifest.py` & `dependencies.py` (`bool`/`float` `axiom_api`, marqueurs PEP 508, `custom.table`), `registry.py` (`activate=False`, pile réversible services) & `context.py` (`_assert_active`) & `kv_store.py` (zéro DDL en lecture, `BEGIN IMMEDIATE`) & `mods/__init__.py` (alias `_`), `store.py`/`llm_creator.py`/`tester.py`/`scaffold.py`/`dev.py`/`mods_cmd.py`/`play.py` (blocage `file://` distant, `\` Zip Slip, retrait `/tmp` de `/api/mods/apply`, échappement TOML), et Phase 0/persistance (`saves.py`, `events.py`, `dev.py`, `decompile.py`, `session.py`, `checkpoint.py`, `savestore.py`, `config.py` deepcopy, `storage_registry.py`, `schema.py`, `regenerate.py`, `arbitrator.py`, `rules.py` casse insensible).
- **Lot 10 (`audit-fixes-lot10-mods-et-ui`) ✅** : unification singletons via `get_service` + `on_cleanup`, `GeminiClient` cache streaming + flush system final, `axiom.illustrations` ComfyUI négatif préservé + `_epoch_valid` fail-closed, `axiom.inventory` validations `move`/`remove` + fork tour 0, `axiom.time` `CalendarConfig` & garde `minutes_per_year <= 0` & époque Chronicler, `axiom.sillytavern` import `PIL` paresseux, `axiom.world` `plot_armor` & résolution casse, `axiom.living_memory` garde `_busy`/mode + époque batch + trim `history` au rollback, `cancel_next_launch`/`cancel_disable_next_launch`, Qt (`SettingsDialog`, `CreatorStudioView`, `TabletopView`, `main_window.py`, `main.py`) & Web (`TURN_BUSY`/`TURN_CANCEL`/404 toggle/400 `turn_id <= 0`, `web/app.js`).
- **Lot 11 (`audit-fixes-lot11-tests-ci-docs`) ✅** : réparation des tests cassés (`test_patching_system.py`, `test_mod_store_and_packaging.py`) et tautologiques (`test_audit_fixes_lot4_to_lot6.py` vrai `ModLoadError` symlink, `test_audit_fixes_lot3.py` vrai HTTP 422 sur `ThreadingHTTPServer`, `test_memory_mods.py` vrai test époque `living` avec LLM scripté, `test_web_and_mods_ui.py` cleanup `ACTIVE_SESSION`), durcissement `conftest.py`/`export_engine.py`/CI (`test_vector_threading.py`), ajout de `tests/test_audit_fixes_lot8_to_lot10.py` (12/12), et mise en conformité finale de la documentation (`README.md`, `docs/guides/mods*.md`, `ARCHITECTURE.md`, `PENDING.md`, `ETAT_REEL.md`, `TODO.md`, `AXIOM_STATUS.md`, `maintenance/README.md`).
- **Lots 12–15 (`audit-fixes-lot12-a-15`, 2026-12-18) ✅** :
  - **Lot 12 (crashs directs HEAD)** : `registry.purge_mod` sur pile `_services`, `savestore.py` (`paths` + `_SAVE_FILE_PREFIX` + validation/rollback assets), `Session.load` (`get_connection` + reset `_last_game_state_tag`), `living_memory.py` (`get_session_epoch_manager` + `raise_on_error`), `axiom/kernel/dev.py` (`parse_manifest_file`), `loader.py` (`set_patch_mod_order(effective_order)`).
  - **Lot 13 (données, oracle golden & providers)** : `UniversalClient` (`allow_local_samplers=False` sur providers OpenAI-compat, rotation `x-api-key` Claude, repli clés intégrées Gemini), `golden_harness.py` (détection lignes futures orphelines quand `at_turn is None`), `saves.py`/`events.py` (invalidation `Snapshots` + `resolve_stat_key`), `savestore.py` (`__getattr__` `_RUNTIME_COPY`, `closing()`, rollback/cleanup, copie complète assets sur `duplicate_save`), `axiom/dev.py` (zéro SQL `Item_Instances` dans le noyau), `session.py`/`canonize.py`/`regenerate.py`/`arbitrator.py`/`axiom.rag` (`rag_queried`), `axiom.living_memory` (`raise_on_error` + filtre `stale=1`), `axiom.inventory` (isolation `save_id` + cycles/`MAX_NEST_DEPTH`), `axiom.time` (`CalendarConfig` + transaction atomique `ChroniclerEngine.run()`).
  - **Lot 14 (sécurité Web & stabilité Qt)** : confinement HTTP 403 sur 15+ routes `main_web.py` + 409 doublon + correction double-imbrication `/api/universes/import` + `turn_id == 0` + `is_mod_usable("axiom.time")` + bascule différée `axiom.ui.web` + `RLock`/`BrokenPipeError`/`cancel_event` ; `web/app.js` ; Qt (`TabletopView`, `ConstantsSidebar`, `SettingsDialog` isolation slots tiers + `report_fault` + champs DRY/`trim_stop`) & `HardcoreWorker` purge complète.
  - **Lot 15 (noyau, importer, safe-mode, mods, packaging & tests)** : `loader.py` (`version_satisfies` dans `dependents_of`, promotion `minimal_chat` avant cascade `axiom.world`, `--safe-mode` storage), `registry.py` (reset `_exclusive_rank` sur `set_mod_order`), `importer.py`, `llm_creator.py`/`mods_cmd.py` (validation avant `test_mod`), `tester.py` (`mods.axiom.ui.*`), `store.py` (`"."`, `axiom_api`), nettoyage singletons (`axiom.turn`, `minimal_chat`, `rag`, `illustrations`, `stat_dynamics`, `community.survival`), `packaging>=23.0`, `tests/test_audit_fixes_lot12_to_lot15.py` (14/14) et 3 lots CI complets (**1 445/1 445 passants**, 0 échec).

- **Lot 16 (`audit-fixes-lot16-verification-2026-12-18`)** : vérification code-first des statuts (K2, K7, K9, M1, 0a, TICKET-104 repassés en partiel/⚠) + corrections : regenerate garde le mode de jeu (TICKET-129 pt 1), inventaire sans événement fantôme + indice de correction (TICKET-130), texte des croyances restauré au rewind/fork (TICKET-131), web 409 pendant un tour (TICKET-135), température 0,7 explicite respectée + CLI qui suit les réglages (TICKET-137). Tests `tests/test_audit_fixes_lot16.py` (6/6). Relevé en passant : pollution de l'importeur entre tests (TICKET-138).
- **Lots 17–20 (`audit-fixes-lot17-a-20`, 2026-12-22) ✅** : audit code-first complet sur `HEAD = 5d7345c` + 4 lots de corrections ciblées (`TICKET-131`, `135`, `137`, `138`, `139`→`144`) :
  - **Lot 17** : crash `llm_creator.generate_mod` (`resp.tool_call`), mort Hardcore Qt (`_vector_worker` → `_vector_init_worker`/`_vector_update_worker`), Claude Qt Test/Browse (`anthropic_*`), fuite FD ChromaDB (`VectorMemory.close()`, LRU 16 + éviction `RagService`, purge importeur `conftest.py` → 0 `Errno 24`).
  - **Lot 18** : `UniversalClient`/`ArbitratorEngine` préservent `temperature=0.7` explicite ; `axiom.living_memory` (`stale=0` après restauration, soft-delete réversible, vidage `_pending` au rewind, JSON backtické) ; `package.py` purge `Entities WHERE origin='runtime'` ; `axiom.inventory` (anti-cycle, conteneur sur `remove`, `Item_Definitions` au fork) ; `conn.backup` WAL-safe (`savestore.py`/`canonize.py`) ; `Session.load`/`fork` séparés ; `State_Cache`, `regenerate.py` (`TurnWriteBatch`, époque, `in_chat`), `compile.py` (hash custom + `SAVEPOINT` hooks), `epoch.set_epoch` & `saves.py`.
  - **Lot 19** : `PUBLIC_SLOTS` (`axiom.help_system:contributions`) + SemVer pré-release ; `patcher.py` (faute hors gel, `_freeze_lock`, `AROUND`) ; `resolver.py` (chaîne de conflits) ; `loader.py` (`STATE_NEXT_LAUNCH`, `cancel_next_launch`, `_can_cascade_hot`, priorité `[storage]`) ; `manifest.py`, `store.py` (`MOD.TOML`), `mods_cmd.py`, `scaffold.py`/`tester.py`/`dev.py` ; `axiom.world:custom_rules` isolation, `axiom.time` `GenerationCancelled`, `axiom.illustrations` rename atomique sous époque, `axiom.turn` `in_chat`.
  - **Lot 20** : confinement Web (`_validate_store_repo_url`, extensions import/unpack, `allow_bundled=False` sur mutantes), 409 `TURN_BUSY` + `ACTIVE_SESSION_LOCK`, `GenerationCancelled` → 409, cascade `STATE_NEXT_LAUNCH` sur `axiom.ui.web`, `.tab-btn` (`web/app.js`) ; Qt (`help_system`, `MainWindow`, `ModsDialog`, `TabletopView`) ; `golden_harness.py` (lignes futures orphelines à `at_turn == present`, IDs inventaire uniques, `_REGISTRY_LOCK`) ; `tests/test_audit_fixes_lot17_to_lot20.py` (19/19) et 3 lots CI complets (**1 470/1 470 passants**, 0 échec).

**Ce qui reste réellement ouvert / différé (non masqué) :**
1. **Architecture noyau neutre (`K12`, `C4`, `TICKET-111`)** : le tour est sorti (2026-12-24) ; `prompts.py` (hors narration), `schema.py`, la décision du Héros dans `Session` (TICKET-145), `KernelStepContext` et `llm_creator.py` vivent encore dans `axiom/`.
2. **Paquet PyPI `axiomai-engine 1.0.0` (`S5`)** : ne pas publier tant que le mode headless sans dossier `mods/` ne dispose pas d'un repli minimal ou de mods de base embarqués.
3. **Licence & Store distant (`S2`, `S3`)** : question juridique ouverte (`docs/licensing_mods.md`), pas de serveur de store déployé, pas de commande `uninstall`.
4. **Fonctionnalités / UX différées** : section déclarative `[schema]` dans `mod.toml` (`0e`, `TICKET-113`), harnais golden dans `axiom mod test` (`C3`), génération d'illustrations asynchrone via `ctx.spawn_job`, et décision humaine `D-6` (`maintenance/collab/`).
5. **Écarts à la vision relevés le 2026-12-18** : `axiom.minimal_chat` nommé dans le noyau (D2, TICKET-128, décision utilisateur) ; politique `events` (TICKET-132) ; hooks hors tour `on_state_edited`/`on_narrative_edited` (§6.1, TICKET-133) ; activation à chaud (D-5, TICKET-134) ; tables de mods connues du noyau (TICKET-136) ; regenerate construit ses sections sur l'état après le tour (TICKET-129 pt 2).

