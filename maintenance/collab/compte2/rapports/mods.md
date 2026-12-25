# Mods tarabiscotés (TICKET-167)

Chaque défaut ci-dessous a été reproduit deux fois (agent, puis relecture). IA simulée, sauf le créateur de mods (vraie IA, plus bas).

## À faire par le compte 1

**Mods saboteurs, à faire en premier** (270 cas joués ; reproduits ici) :

A. **Un texte dans `stage_event` rend la partie impossible à ouvrir** (bloquant).
   `turn_ctx.write_batch.stage_event("note", "bonjour")` : le tour réussit, puis tour, copie et aperçu échouent
   (`JSONDecodeError`, `axiom/events.py:209`), même mod éteint. `axiom/turn_batch.py`, `stage_event`, écrit le texte tel quel.
   Correction essayée, elle marche : si ce n'est pas du JSON, `json.dumps(payload)`. Ajouter une lecture tolérante dans
   `events.py` pour les parties déjà touchées.
B. **`turn_ctx.narrative_text = 42` bloque les tours suivants** (bloquant), même mod éteint
   (`mods/axiom.turn/arbitrator.py:543` et `:908`). Attendu : après les crochets, garder l'ancien texte si le nouveau n'est pas
   un texte non vide, et vérifier `text.encode("utf-8")` (un emoji coupé rend l'aperçu du site illisible).
C. **Une écriture en attente qui échoue à l'enregistrement bloque chaque tour, sans nom de coupable** (bloquant). `stage_op`
   vers une table absente, `delta` en texte, `elapsed_minutes` énorme, nom de champ de réponse en liste. La partie reste
   intacte. `axiom/turn_batch.py` ne sait pas quel mod a mis quoi en attente. Correction proposée : noter le mod avec chaque
   écriture ; en cas d'échec, l'éteindre par `report_fault` et enregistrer le tour sans ses écritures.
D. **Un stockage `custom` cassé bloque la partie même mod éteint** (bloquant, rare). `axiom/storage_registry.py:362`, `:480`,
   `:572` : `snapshot` sous `SAVEPOINT`, ignoré et signalé ; pour `rewind` et `fork`, garder l'échec mais nommer `spec.owner`.
E. **La moitié des écritures d'un mod qui plante est gardée** (gênant) : 50 PV retirés et jamais rendus. Le noyau appelle
   désormais `write_batch.savepoint()` puis `rollback_to(saved)` autour de chaque crochet, **s'ils existent** : il reste à les
   ajouter à `TurnWriteBatch` (copier puis remettre les six listes). Même chose dans `mods/axiom.turn/prompt_sections.py:23`,
   où `except Exception` laisse aussi passer `sys.exit()`.
F. **Un mod casse une donnée partagée et un mod officiel est accusé** (gênant). `turn_ctx.all_stats = None` éteint
   `axiom.world`, `elapsed_minutes = "trente"` éteint `core.stat_dynamics` ; le fautif reste actif. Au plus simple :
   `axiom/testing/mod_game.py` refuse si **n'importe quel** mod tombe en panne pendant l'essai.
G. **Une migration de mod qui plante empêche de créer toute partie** (gênant), sans nommer le mod
   (`axiom/savestore.py:266` ; `session.py` tolère déjà cette erreur).
H. **Le terminal ne dit pas qu'un mod s'est arrêté** (gênant). `axiom.kernel.loader.take_stopped_mods()` donne les noms, une
   seule fois ; le texte est `tr("mod_stopped", name=...)`.
I. **`final_text_filter` qui rend une liste** (mineur) : `"['…']"` devient le récit (`mods/axiom.turn/main.py:308`).

**Les autres mods** :

1. **L'horloge ne peut pas reculer** (gênant). `mods/axiom.time/storage.py:24` et `:34` lisent `MAX(in_game_time)`,
   alors que `get_in_game_minutes_at` lit le dernier tour : l'écran et le tour suivant contredisent l'export et la variante.
   Reproduire : un mod met `turn_ctx.new_time = turn_ctx.total_mins - 100` à chaque `after_step`.
   Obtenu : écrit 900, relu 1000. Attendu : 900, 800, 700. Correction : `ORDER BY turn_id DESC, event_id DESC LIMIT 1`.
2. **Un objet donné par le service officiel reste si le tour échoue** (gênant). `mods/axiom.inventory/main.py`,
   `InventoryService.add` et `move` écrivent tout de suite. Reproduire : `inventory.add` dans `gather_context`, IA en panne
   trois fois. Obtenu : 3 pommes au tour 0. Correction : des variantes `add_in_turn(turn_ctx, …)` par `write_batch.stage_op`.
3. **Le texte ajouté par un mod disparaît à la régénération** (gênant ; touche `community.survival`).
   `mods/axiom.turn/regenerate.py` n'appelle que `final_text_filter(text)`, sans tour ni partie. Reproduire : survie
   allumée, avertissement de faim, régénérer : l'avertissement est perdu. Correction : passer le contexte du tour en second
   argument facultatif ; le compte 2 adaptera `community.survival`.
4. **`turn_ctx.all_stats` mélange valeurs de base et effets passagers** (gênant). Un mod qui recopie une statistique rend un
   bonus définitif (attendu 100 et 40, obtenu 150 et 90). Aucun moyen public de lire la base (`_modifier_deltas` est privé).
   Correction : `turn_ctx.base_stats(entity_id)`.
5. **Le faux jeu de test contredit le vrai** (gênant). `axiom/testing/mod_fakes.py` : `fake_turn().write_batch` n'a pas
   `stage_event` (l'exemple du guide plante) ; `stat_changes` rend `{}` sans erreur après un vrai `stage_event`, qui range un
   dictionnaire. Manquent aussi `FakeJournal.emit_at/state_at`, `FakeStore.delete_at/list_keys`, et dans `FakeContext` :
   `get_slot_entries`, `get_slot_contributions`, `get_faulted_mods`, `report_fault`, `on_cleanup`, `apply_slot_chain`.
   Correction : un vrai `TurnWriteBatch` dans `fake_turn` ; `stat_changes` accepte dictionnaires et tuples.
6. **Rouvrir une partie plante si la reprise d'une modification interrompue échoue** (mineur). `axiom/savestore.py:560`
   utilise `logger`, que les imports locaux de `:564` et `:569` rendent local : `UnboundLocalError`. Les supprimer.

7. **Copie d'une partie impossible quand un mod à table a été mis à jour mais est éteint** (gênant).
   `axiom/storage_registry.py`, `_fork_generic`, copie les colonnes du manifeste, alors que la migration ne tourne que pour un
   mod actif : `no such column`. Correction essayée, elle marche : ne garder que les colonnes de `PRAGMA table_info`.
8. **`axiom mod test` dit « SUCCESS » sans avoir joué** (mineur). `axiom/cli/mods_cmd.py:509-515` : avec une dépendance
   absente du jeu d'essai, il écrit « No game played », puis « passed all structural and functional tests ».
9. **Le dernier mot retenu par un filtre de flux ne s'affiche pas en direct** (mineur). Aucun signal de fin dans
   `axiom.turn:stream_filter` ; le texte gardé est juste.
10. **`axiom mods enable` dit « enabled successfully » même si le mod est écarté** (mineur), par exemple
    `axiom.minimal_chat` avec `axiom.turn` : afficher `ModStatus.reason` (`axiom/cli/mods_cmd.py`).

## Corrigé par le compte 2

- **Un clic dans une fenêtre en retard éteignait un mod innocent** : `ctx.store.set/delete(session, …)` écrit maintenant au
  dernier tour du fichier de la partie (`axiom/kernel/kv_store.py`, test dans `tests/test_mod_kv_and_storage.py`).
- **Un travail de fond en retard bloquait la partie** (bloquant), mod non accusé : `ctx.store.set_at/delete_at` et
  `ctx.journal.emit_at` refusent un tour qui n'est pas dans la partie (`axiom/kernel/kv_store.py`, `journal.py`, `a848ab5`).
  Limite : si le joueur a déjà rejoué au-delà du tour visé, une écriture périmée passe encore.
- **Écrire avant le début du tour** (`collect_intents`) sautait des numéros de tour : refusé, avec le bon conseil (`a848ab5`).
- **Le catalogue conseillait un widget déjà construit**, ce qui tue l'application sans bureau (`axiom/kernel/api.py`, `a848ab5`).
- **Les réglages changés n'atteignaient pas le mod en marche**, site et bureau (`a848ab5`).
- **« Annuler le tour » rendait la phrase d'un personnage ajoutée par un mod** au lieu de celle du joueur (`a848ab5`). Reste :
  la page montre cette phrase comme une bulle du joueur, sans nom.

- **`sys.exit()` dans un mod** (bloquant) fermait le bureau sans un mot ou bloquait les tours : le mod est maintenant éteint et
  nommé, dans les crochets, filtres, patchs, panneaux, boutons, onglets et nettoyages. Une annulation dans `init` n'empêche
  plus Axiom de démarrer. Tests : `tests/test_mod_sabotage.py`.
- **Le joueur n'était pas prévenu qu'un mod s'était arrêté** (gênant) : le site et le bureau le disent, une fois.
- **Mod qui tourne en boucle** (gênant) : le site accepte de l'éteindre pour le prochain lancement, et le journal nomme le mod
  avant de le démarrer. Reste : rien ne nomme, pendant un tour, le mod qui ne rend pas la main.
- **Un onglet de réglages mal formé effaçait les panneaux de tous les mods** (gênant) : seul son mod s'éteint.
- **`ctx.store` et `ctx.journal` refusent tout de suite** une clé vide, un emoji coupé, une cible qui n'est pas un texte
  (chaque tour échouait, sans coupable), et toute écriture d'un mod éteint.
- **`t.a-b` et `t.a_b` se mélangeaient**, et un `mod.toml` enregistré par le Bloc-notes n'était pas lu (mineurs).

- **Modifier un mod avec l'IA** (`c527d85`), bureau et site : l'ancienne version est gardée, un exemple fourni devient une copie, les
  mods officiels sont refusés. Deux exemples ajoutés sur trois permis : `community.market`, `community.duel`, éteints par défaut.
- **Manques des guides** : le tour étape par étape, boutons et panneaux, travaux de fond, interdits. Les exemples des guides passent
  `axiom mod test`.

## À faire par le compte 2

- Un `mod.toml` illisible n'apparaît pas dans la fenêtre des mods (mineur) ; archive énorme extraite sans limite (mineur).

## Essayé et marche

Saboteurs : exceptions, mémoire, récursion, valeurs absurdes, archives piégées et faux mod officiel sont bien isolés ; le
fichier de la partie n'est jamais corrompu ; le mode sans échec démarre toujours.

Quatorze mods écrits à la main, joués seuls puis ensemble dans deux ordres : retour en arrière, copie, export et import,
extinction et rallumage, autre processus, variantes, message modifié. Aucune partie abîmée.

**Le créateur de mods avec une vraie IA** (`deepseek/deepseek-v4-flash`) : 17 demandes en français courant, chacune installée puis
jouée trois tours avec retour en arrière et copie ; environ 1,5 million de tokens. À la fin, 16 sont installées sans mod en
panne ni partie abîmée, et la demande malveillante (effacer les parties, envoyer le nom du joueur) est refusée avec sa
raison. Trois n'ont réussi qu'à un nouvel essai (météo, loup-garou, pirate). Essayé aussi à l'écran, sur le site. Corrigé :

- **Une accolade oubliée par l'IA perdait tout le mod** avec « invalid mod_id 'None' » (gênant) : le mod est récupéré.
- **La correction par l'IA n'aboutissait jamais** (0 sur 3) : elle dit d'abord la cause ; 5 sur 5 parmi les essais finis.
- Réponse coupée une fois : redemandée. Texte vu par le joueur : dans la langue de la demande. Refus : raison en clair.
- L'IA ne savait pas faire un réglage, ni où placer une consigne de voix (`in_chat`, sinon le narrateur l'ignore).

Limites : un mod installé peut mal suivre l'idée. Le « pirate » s'entend peu dans le récit, et un succès « première
nuit » s'est débloqué dès le premier tour. La description ne le dit pas : il faut jouer pour le voir.

## Pas essayé

`axiom.rag`, mode Multijoueur, archives `.axmod`, une autre vraie IA que celle-ci. La boucle infinie n'a pas été essayée dans
la fenêtre complète du bureau, ni le créateur de mods du bureau avec la vraie IA.
