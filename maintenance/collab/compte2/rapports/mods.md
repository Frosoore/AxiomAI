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

## Corrigé par le compte 2

- **Un clic dans une fenêtre en retard éteignait un mod innocent** : `ctx.store.set/delete(session, …)` écrit maintenant au
  dernier tour du fichier de la partie (`axiom/kernel/kv_store.py`, test dans `tests/test_mod_kv_and_storage.py`).
