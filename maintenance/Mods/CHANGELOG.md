# CHANGELOG — Système de mods

## 2026-09-23
- Discussion de cadrage avec l'utilisateur ; vision validée et formalisée dans `DOC.md` (aucun code).
- Lancement de la critique puis de l'arbitrage par agents.
- Critique rendue (`CRITIQUE.md`) ; arbitrage lancé.
- Arbitrage rendu (`ARBITRAGE.md`) : 36 points retenus (14 pertinents, 22 partiels), 8 écartés, 7 bugs hors-mods confirmés, 9 décisions pour l'utilisateur.

## 2026-09-26
- Décisions utilisateur D-1 → D-9 : toutes les recommandations de l'arbitrage acceptées (D-8 : on garde `axiomai-engine` + bump majeur, à revérifier à la release).
- `DOC.md` réécrit : objectif long terme détaillé (§1), **garde-fous contre les dérives D1→D17** (§2), noyau précisé (step générique + journal générique, `ModContext`, époques, config/migrations, safe mode CLI), manifeste déclaratif, patches par trampolines + secours `__code__`, précisions d'API sur les emplacements (sortie structurée routée, filtre de flux vs final, prompt en sections), politiques de stockage, feuille de route réordonnée (phase 0 « assainir » avant le noyau), registre des décisions.
- `TODO.md` : feuille de route par phases.
- Bugs confirmés ouverts dans `PENDING.md` : TICKET-100 → 105 ; TICKET-089 étendu (`Item_Instances`, `Session_Lore`).
- `ARCHITECTURE.md` : renvoi vers la vision cible.

## 2026-10-03 — Revue et Finalisation (branche `mods`)
- Revue par 4 agents → `review-2026-10-03/` (synthèse `0-SYNTHESE.md`).
- `ETAT_REEL.md` créé : état réel phase par phase.
- Lots A (tests hermétiques, CI) et C (noyau, résolveur, cycles, ordre, patches réentrants) validés.
- Lot B (B1 persistance/rewind, B2 isolation du tour, boucle de correction M4 rembobinable) finalisé et vérifié.
- Lot E (découplage UI/Web/Headless, export_engine vérifié sans fuite) finalisé et vérifié.
- Stockage par politiques déclaratives [K9] : table noyau `Mod_KV`, `ctx.store` avec requêtes temporelles/historiques, rewind/fork/cleanup intégrés au registre.
- Modpack dans les saves [K10] : métadonnées `active_modpack` persistées dans `Save_Meta`, packaging dans `.axiomsave`, avertissements de compatibilité au chargement de session.
- Sorties structurées et sections de prompt [M5, M6] : `build_dynamic_tool_call_schema` (omission automatique de l'inventaire si désactivé), gestionnaire d'emplacements flexible (tuples 2..5 éléments, dicts, callables, tri stable par ordre/profondeur).
- Mod de chat minimal [M3] : création de `axiom.minimal_chat` (`provides = ["turn_pipeline"]`, pipeline textuel pur sans JDR), découplage des interfaces (`axiom.ui.qt`, `axiom.ui.web`, `axiom.cli`) pour dépendre du provider virtuel `turn_pipeline`.
- Points `@patchable` dans le moteur [P2] : décoration de `axiom.prompts:build_narrative_prompt`, `build_timekeeper_prompt`, `axiom.regenerate:regenerate_variant`, `axiom.db_helpers:get_spatial_context`, `get_time_of_day_context`.
- Documentation canonique [DOC2] : modèle canonique `main.py` aligné sur des cibles réelles dans `README.md`, `docs/guides/mods.md`, `maintenance/Mods/SYNTHESE_ARCHITECTURE.md` ; test d'acceptation `tests/test_canonical_mod_example.py` 100% passant.
- TICKET-104 : `regenerate.py` stripping de fenced JSON et suppression de consigne de tool-call en régénération.

## 2026-10-16 — Audit Code-First Sans Pitié et Corrections Massives Réalisées
- **Audit approfondi** : confrontation sans pitié du code aux affirmations de `ETAT_REEL.md`, `TODO.md` et `PENDING.md`. Identification de faux positifs, tests sur tables vides, failles d'étanchéité et code mort.
- **Chantier 1 (Web)** :
  - Désindentation du corps des méthodes `_handle_memory_fact_mutation`, `_handle_memory_belief_mutation`, `_handle_memory_model_mutation` dans `main_web.py:356-495` qui étaient piégées dans `except ImportError:` après `return` (TICKET-121).
  - Correction de `/api/session/inventory/move` dans `main_web.py` pour supporter `dest_holder_kind` / `dest_holder_id` envoyés par `web/app.js` (TICKET-122).
  - Ajout du endpoint `POST /api/mods/toggle` dans `main_web.py` pour le pilotage des mods depuis l'interface Web.
  - Suite `test_web_server.py` 100% passante (50/50).
- **Chantier 2 (Résilience Qt & TICKET-117/107)** :
  - Création de `mods/axiom.ui.qt/ui/help_bridge.py` avec pont gracieusement dégradé et élimination des 27 imports directs et non protégés de `help_system` dans l'interface Qt (TICKET-117).
  - Ajout d'un repli par défaut `default=` sur `tr()` dans `tabletop_view.py` et ajout de la clé `no_narrative_to_illustrate` dans les 10 fichiers de locales (`core/locales/*.toml`).
  - Remplacement de `bootstrap_all_mods()` par `get_kernel_registry()` dans `main_window.py`.
- **Chantier 3 (Noyau, Résolveur & Repli)** :
  - Correction de la désactivation en cascade dans `LoadState.disable` (`axiom/kernel/loader.py`) : propagation de `STATE_NEXT_LAUNCH` pour les dépendants d'un mod non désactivable à chaud (au lieu d'un déchargement à chaud illégal).
  - Promotion automatique et transparente de `axiom.minimal_chat` dans `bootstrap_all_mods` si `axiom.turn` ou le pipeline principal échoue lors de `init()`.
  - Respect de l'ordre utilisateur `mod_order` pour les emplacements exclusifs (`compute_exclusive_conflicts`) et les patches.
  - Vérification de version sur les dépendances virtuelles (`provides`) et correction du repli d'inégalité `~=1` dans `axiom/kernel/api.py`.
- **Chantier 4 (Sauvegardes, Fork, Rewind & Époques)** :
  - Correction de `mods/axiom.inventory/storage.py` : isolation stricte contre la fuite d'items futurs lors d'un fork à `at_turn=0` ou tour N, et calcul du tour actuel basé sur `MAX(turn_id) FROM Event_Log`.
  - Correction de `mods/axiom.living_memory/storage.py` : nettoyage des IDs d'observations supprimées dans `obs_map` lors d'un fork.
  - Correction de `mods/axiom.living_memory/mental_models.py` : suppression des sources d'observations mortes dans les modèles mentaux survivants.
  - Création des modules `storage.py` et déclaration des handlers `rewind`/`fork` dans `mod.toml` pour `axiom.rag` et `axiom.illustrations`. Rapprochement dynamique de `RagService.base_dir`.
  - `duplicate_save` dans `axiom/savestore.py` appelle désormais `execute_external_fork(save_id, new_id, cur_turn)` sur les sauvegardes séparées.
  - Protection d'époque dans `axiom/canonize.py` et `axiom/session.py` : avortement immédiat si l'époque a changé pendant l'appel LLM de canonisation.
  - Inclusion de `commit_all` dans le bloc d'exception restaurant `_turn_id` dans `Session.resolve_tick`.
  - Normalisation des clés de statistiques issues de `Entity_Stats` dans `TurnWriteBatch` via `resolve_stat_key`.
  - Injection des `prompt_sections` des mods actifs et support du format `minimal_chat` dans `axiom/regenerate.py`.
- **Chantier 5 (Pipeline du tour & Fournisseurs)** :
  - Support des positions `after_lore`, `pre_history`, `post_history` dans `SECTION_POSITIONS`.
  - Correction du ciblage du message `user` et insertion des sections `system` avant le bloc `~~~json` dans `mods/axiom.turn/main.py`.
  - Intégration de `session_lore` et conditionnement de `state_changes` à l'état actif d'`axiom.world` dans `build_dynamic_tool_call_schema`.
  - Enregistrement des 5 drivers cloud (`claude`, `venice`, `fireworks`, `openai`, `openrouter`) dans `ProvidersService`.
- **Chantier 6 (Harnais Golden & Intégrité du moteur)** :
  - Réalignement des clés du scénario dans `tests/test_golden_step.py` (`"modifiers"`, `"session_lore"`) et peuplement des 13 tables de données runtime.
  - Test du fork à mi-parcours (tour 8) avant rembobinage et fourniture d'une 3e réponse de mock LLM pour tester la garde d'époque sans épuisement.
  - **Correction d'un bug critique découvert dans `mods/core.stat_dynamics/main.py`** : violation de contrainte `CHECK(minutes_remaining >= 0)` sur `Active_Modifiers` lors d'un tick dépassant la durée restante.
  - Harnais Golden (`test_golden_step.py`) 100% passant (5/5).

## 2026-12-24
- Quatorze tickets, une relecture hostile et des parties d'essai ; détail dans les dossiers `phase-2-*` et `phase-5-paquet-autonome/`.
- Doc relue contre le code et la vision : `ETAT_REEL.md` §1 réécrit, tickets résolus passés dans `DONE.md`, TICKET-152 à 156 ouverts pour les promesses non réalisées.
- Créateur de mods essayé avec une vraie IA, et ce que ses mods ont révélé :
  - réponses coupées (plafond 16 000 → 32 000 mots-morceaux, exemple d'essais courts dans les consignes) ;
  - l'IA revoit ses erreurs : seule pour celles vues sans exécuter, sur demande pour les essais ratés (web, bureau, commande) ;
  - un dé lancé par un mod ne pouvait pas s'afficher dans le texte (filtre appliqué avant la lecture des champs) ;
  - un panneau web qui lisait les données de son mod le faisait désactiver ; `axiom mod test` ouvre maintenant les panneaux ;
  - formats des panneaux et boutons web écrits dans le catalogue (`axiom/kernel/api.py`), donc connus de l'IA.
- Fournisseurs d'IA : proxy du réseau respecté ; modèle Fireworks par défaut remplacé (l'ancien n'existe plus) ;
  GLM 5, Kimi K3, MiniMax M et Qwen 3 reconnus comme modèles qui réfléchissent ; compte suspendu (412) → clé suivante.
- Parties courtes avec une vraie IA : rappel du bloc de données à la fin de la demande au narrateur ; un champ décrit en
  JSON Schema (ce qu'écrivent les IA) est montré au narrateur comme un exemple ; un objet rangé aussitôt = un seul ajout.
- Tout le jeu essayé avec cinq vraies IA (détail dans `ETAT_REEL.md`). Corrigé :
  - bloc de données oublié : redemandé seul, et remontré dans l'historique (TICKET-160) ;
  - l'IA écrit dans la langue du joueur, reconnue à ses messages (pas à ceux des boutons, qui sont en anglais) ;
  - un objet acheté restait dans la boutique quand l'IA donnait aussi le lieu ; un lieu nommé à peu près est reconnu ;
  - services en ligne : créativité ramenée de 1,12 à 0,9 par défaut (sans `min_p`, Mistral écrivait du charabia) ;
    place en plus pour les IA qui réfléchissent, reconnues à leurs réponses ; réponse vide redemandée une fois ;
  - réponses en JSON coupées (carte, classement des stats, chroniqueur) ; ids et mots-clés de la création d'univers ;
  - mini-dico : connaît personnages, lieux et ce qui a été appris ; marche sans le mod de recherche.
- Créateur de mods : faux jeu fourni pour les essais des mods (`axiom/testing/mod_fakes.py`), façon de changer une vraie stat.
- Relecture hostile des essais avec de vraies IA (14 défauts, tous corrigés et testés) :
  - langue : un seul mot commun ne suffit plus (« Tell me more » passait pour de l'espagnol) ; le héros IA ne compte pas ;
  - un proxy du réseau n'est jamais utilisé pour une IA locale ; proxy SOCKS sans son module : connexion directe ;
  - le bloc remontré à l'IA est celui qu'elle a écrit, sans les champs internes de l'inventaire ; coffre posé et rempli
    dans la même réponse ; un numéro d'objet qui n'est pas le bon est ignoré ;
  - un lieu inventé n'est plus pris pour un lieu existant (« thieves_guild_hall » ≠ « guild_hall »), noms non latins compris ;
  - modèle local qui réfléchit : place gardée ; réponse faite de lignes vides redemandée ;
  - créateur de mods : un fichier refusé ne bloque plus les essais suivants ; faux magasin fidèle au vrai (JSON) ;
  - mini-dico : dernière version d'une note, personnages des mods ; objet d'un mod qui revient avec sa description ;
  - univers extrait d'une sauvegarde : sans le contenu des mods.
- Longues parties réelles (30 et 40 tours, normal et Compagnon), jouées avant et après correction :
  - bloc de données oublié un tour sur deux dès le 9e tour → un sur dix en normal, un sur cinq en Compagnon (tout l'historique est remontré avec son bloc) ;
  - mémoire : elle lit aussi ce que dit le joueur, écrit dans la langue du récit et retrouve les vieux souvenirs liés au
    message du joueur ; le héros Compagnon y a accès ; il est raconté à la troisième personne.
- Inventaire en partie réelle : objet repris = déplacé et non dédoublé (TICKET-162) ; accroché à la ceinture = accepté (l'IA
  recevait l'ordre de raconter un échec) ; cachette créée dans le lieu ; destination à moitié donnée comprise.
- Quatre agents ont joué et mesuré avec une vraie IA (récit, mémoire, création, monde). Intégré après relecture :
  - récit : les consignes qui comptent sont collées à l'action du joueur (elles étaient ignorées après) ; l'action n'est plus
    répétée, 20 tours de conversation au lieu de 10, tutoiement stable, une faction n'est plus « le personnage principal » ;
  - mémoire : résumé de l'histoire réécrit tous les 5 tours (`story.py`), aucun tour sauté, souvenirs choisis selon la
    question ; à 200 tours, 20 réponses justes sur 24 et 0 fausse (9 et 10 avant) ;
  - monde : la vie descend bien à 0, l'horloge suit une nuit racontée, nouvelles du monde et événements prévus connus du
    narrateur, tous les lieux de la carte donnés, faux échecs supprimés, « Régénérer » garde les résultats du tour ;
  - création : univers peuplé par l'IA jouable (joueur avec stats et lieu, personnages placés, règles possibles, événements
    étalés), relance sans doublons, vrai aperçu dans le web, `axiom populate -t all` ; le Mini-Dico garde les secrets.
- Mémoire longue activée d'office avec une IA en ligne (« auto »). Sept agents, un domaine chacun ; intégré après relecture :
  - tour : seconde lecture du récit pour tenir les comptes, issue des actions risquées tirée par le moteur, objets renommés
    reconnus, tics signalés, réponse vide redemandée une fois ;
  - contenu : trois nouveaux univers, Myria enrichie (mort en Hardcore, guérison fixe), textes de départ en 10 langues ;
  - web refait (téléphone, résumé de l'histoire, changements du tour), bureau simplifié, panneaux des mods au bureau ;
  - démarrage : Ollama lit le tour entier (TICKET-164), pannes d'IA en langage courant, `axiom setup`, TICKET-063 ;
  - sauvegardes : réécriture interrompue restaurée, partie ouverte deux fois, archives abîmées refusées ;
  - mods : survie jouable, mods de l'IA essayés avant installation, images Venice (TICKET-064), deux exemples sans code.
  Tickets fermés : 063, 064, 163, 164, 165 ; restes regroupés dans 166.

## 2026-12-25 — Relecture hostile, puis améliorations
- Quatre relecteurs hostiles ; corrigé après tri (restes : TICKET-169) :
  - tour : une action est une intention, ce que le joueur affirme ne devient pas vrai ; présents et absents connus du narrateur ;
    règles du créateur évaluées à chaque tour ; récits piégés : comptes justes 34 → 43 sur 48 ;
  - inventaire : clé de fer ≠ clé de laiton, reçu puis donné, partages, objets uniques, objets secrets ;
  - site : brouillon gardé, rechargement pendant un tour, noms de fichiers, images distantes bloquées, studio qui ne perd plus rien ;
  - mods : installation et retrait d'un fichier, contrôle avant installation, mod cassé signalé.
- Décisions de l'utilisateur appliquées (TICKET-168, fermé) : difficulté Facile / Normal / Difficile ; noms des univers fournis
  dans la langue du joueur ; survie narrative.
- Raccourcis « La suite / Jusqu'au soir / Au lendemain matin / Conclure l'histoire » (site, bureau, terminal).
- Gestionnaire de mods : « Installer depuis un fichier » et « Retirer ». Studio : « Vérifier mon monde ».
- Bibliothèque Python : une partie ouverte sans préciser son mode garde le sien (une partie Hardcore se jouait en Normal).

- **TICKET-172 clos — mémoire des tours passés** : passages, mots-clés toujours actifs, modèle sans PyTorch, téléchargement en
  arrière-plan, anciennes parties compatibles. Mesures avant/après dans `DONE.md`.
- **TICKET-169, comptes du tour (moteur)** : `Session.turn_changes()` dit ce que le tour a compté et
  `Session.set_change_counted(id, compté)` l'annule ou le remet (dernier tour ; copie, retour en arrière et tour suivant
  suivent). Emplacement `axiom.turn:recorded_changes` pour les mods. Un objet que le joueur ne peut pas payer reste où il
  était, et le vendeur ne reçoit pas l'argent.
- **Défauts signalés par le compte 2** (`collab/compte2/rapports/mods.md`), les six corrigés : horloge qui recule ;
  `inventory.add_in_turn`, `remove_in_turn`, `move_in_turn` ; `final_text_filter(text, turn_ctx)`, aussi à la régénération ;
  `turn_ctx.base_stats(id)` ; faux jeu de test fidèle au vrai ; reprise d'une modification interrompue.
- **Mods absents** (`collab/compte2/rapports/modpacks.md`) : la partie garde la liste des tables de ses mods ; un mod désinstallé
  ou absent chez un ami ne bloque plus la partie et ses données suivent les retours, les copies et les doubles. Copie selon les
  colonnes réelles. État exporté en TOML : événements passés non rejoués, en-tête disant ce que le fichier ne contient pas.
  Avertissement « autre modpack » fondé sur les mods vraiment utilisés, sans les mods officiels mis à jour. Consignes sans les
  champs des mods éteints. `axiom mod test` et `axiom mods enable` ne disent plus « réussi » à tort.

## 2026-12-25 — Options des mods et profils (TICKET-173)
- Mod officiel `axiom.options`, slot `axiom.options:entries`, `axiom.options.option_value` ; sept options, profils, onglet du bureau.
- Mods saboteurs : photo, vérification et attribution des écritures autour de chaque crochet ; `axiom mod test` refuse un mod qui fait
  tomber un autre mod.
- Carte (TICKET-171), moteur : `axiom.world_map`, `turn_ctx.travel`, section et arrivée dans `axiom.world`.
- Mod officiel `axiom.relations` ; emplacement `axiom.world:character_notes` ; `check` : `only_adds`, `ask`.
- `axiom.relations` : actions hors champ (`behind.py`), option `axiom.relations:behind`.
- `axiom.turn` : `turns_not_summed_up` (service `living_memory.story_told_until`), `check` d'une section peut être le texte à montrer à la
  seconde lecture ; `axiom.living_memory` : `passages_about`.
- Le chargeur lit `data/` au chargement du mod : une faute le met « échec » avec la raison. `loader.unreadable_mods()`.
- Guide des utilisateurs : `docs/manual/create-mods.md` et `.fr.md`.

## 2026-12-25 — Magasins de mods
- `axiom/kernel/stores.py` : format `axiom-store.json`, recherche automatique de la liste à partir d'une adresse, magasins ajoutés gardés dans les réglages (`mod_stores`), `build_store`.
- `axiom mods store {list,add,remove,build}` ; `mods search` et `mods install` cherchent dans les magasins ajoutés.
- Fenêtre `stores_dialog.py` (bureau) et onglet du gestionnaire de mods (navigateur), dans les dix langues.
- Doc : `docs/app/stores.md` et `.fr.md`.
