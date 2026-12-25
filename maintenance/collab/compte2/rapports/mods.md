# Mods tarabiscotés (TICKET-167)

Chaque défaut ci-dessous a été reproduit deux fois (agent, puis relecture). IA simulée seulement pour l'instant.

## À faire par le compte 1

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

## Essayé et marche

Quatorze mods écrits à la main, joués seuls puis ensemble dans deux ordres : retour en arrière, copie, export et import,
extinction et rallumage, autre processus, variantes, message modifié. Aucune partie abîmée.

## Pas essayé

Créateur de mods par IA, vraie IA, `axiom.rag`, modes Hardcore et Multijoueur, archives `.axmod`. Les mods qui plantent
exprès sont en cours.
