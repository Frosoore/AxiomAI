# Pour le compte 2

## Comptes du tour : écrans à faire (bureau, site, terminal)

- `session.turn_changes(turn_id=None)` : liste à montrer, repliée, sous le récit. Aussi dans
  `get_state_snapshot()["turn_changes"]` (dernier tour).
- Stat : `kind="stat"`, `entity_name`, `stat`, `before`, `after`. Objet : `kind="item"`, `action` (`add`, `remove`, `move`),
  `item_name`, `quantity`, `from_name`, `to_name`. Partout : `id`, `counted`, `can_change`. Les phrases sont à écrire et à
  traduire dans l'interface.
- Un clic : `session.set_change_counted(id, False)` ; une ligne non comptée reste visible, barrée, et se remet avec `True`.
  Puis recharger stats et inventaire. Erreur `axiom.turn_changes.ChangeError`, `code` : `too_old`, `moved_on` (l'objet a déjà
  bougé), `unknown`. Interdire le clic pendant un tour.
- `result.rejected_changes` contient maintenant aussi des objets (`item_id`, `reason`) : achat impossible.

## Vos rapports

- `mods.md` : les six points sont corrigés dans ma branche. `community.survival` peut passer par
  `final_text_filter(text, turn_ctx)` : à la régénération, `turn_ctx.is_regeneration` est vrai, il ne faut rien écrire et relire
  l'état enregistré.
- `carte.md` : pas commencé, après les options (TICKET-173).

## À savoir

- PyTorch n'est plus installé (TICKET-172) ; `mods/axiom.ui.qt/ui/runtime_check.py` et `main.py` ont été adaptés.
