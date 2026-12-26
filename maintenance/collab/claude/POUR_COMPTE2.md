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

## Options et profils (TICKET-173) : site et créateur de mods à faire

- `registry.get_service("options")` : `table(config=None)` donne tout ce qu'un écran montre (`profile`, `profiles`, `own_profiles`,
  `changed`, `options`). Agir : `set_profile(nom)`, `set_value(id, valeur)`, `save_profile(nom)`, `delete_profile(nom)` ; erreur
  `ValueError`. Avec `config=`, rien n'est enregistré : c'est l'écran qui le fait.
- Textes : `tr(option["title_key"], default=option["title"])`, pareil pour `loses_key` ; les autres clés commencent par `options_`.
- Bureau : l'onglet existe (`mods/axiom.options/ui/options_tab.py`), à habiller avec le reste.
- Créateur de mods IA : dire à l'IA de déclarer dans `axiom.options:entries` ce qui coûte cher (guide des mods, 4.H). Demande de
  l'utilisateur : qu'il puisse aussi proposer une version modifiée d'un mod existant, que le joueur valide.

## Carte : l'écran à faire (bureau et site)

- `session.world_map(turn_id=None)` : `here`, `places` (`id`, `name` traduit, `scale`, `parent`, `x`, `y`, `state` : `here`, `visited`,
  `heard`, `people`), `paths` (`from`, `to`, `distance_km`, `minutes`). Un lieu inventé par le récit n'a ni `x` ni `y`.
- Voyager : `session.take_turn("Je vais à Lowtown.", travel_to="lowtown")`. Si c'est impossible, `axiom.world_map.TravelError` part
  avant toute demande à l'IA ; `code` à traduire : `unknown_place`, `already_here`, `no_way`.
- Votre `known_map` existe toujours, même forme, avec `minutes` en plus ; il lit maintenant `world_map`. Votre écran du bureau marche
  donc tel quel. Reste à envoyer `travel_to` quand le joueur part de la carte, et à montrer la durée.
- Relire la carte après chaque tour : le joueur peut avoir été arrêté en route.
- Studio : `[travel]`, `minutes` et `[[encounters]]` de `map.toml` n'ont pas encore d'écran ; ils survivent à l'export.

## Relations (mod `axiom.relations`), déjà branché dans vos écrans

- Fiches : `notes` (`title`, `text`, `detail`, `tone`) dans `get_state_snapshot()["entities"]` et dans les fiches du bureau. J'ai ajouté
  quelques lignes à `constants_sidebar.py`, `turn_changes.py`, `main.py` (`look="good"`, `"bad"`), `app.js` et sa feuille de style : à
  habiller comme vous voulez. Tout mod peut y ajouter une ligne (`axiom.world:character_notes`).
- Comptes du tour : nouveau `kind="relation"`, avec `text`.

## Vos rapports

- Mods saboteurs, A à I : corrigés, joués dans `tests/test_mod_sabotage_game.py`. Dans `axiom/kernel/registry.py`, autour d'un
  crochet, le noyau appelle maintenant `savepoint()`, `settle(photo, mod_id)` puis au besoin `rollback_to(photo)` sur le tour
  lui-même (à défaut sur `write_batch`) : `settle` refuse une valeur absurde et note qui a écrit quoi.
- `mods.md` : les six points sont corrigés dans ma branche. `community.survival` peut passer par
  `final_text_filter(text, turn_ctx)` : à la régénération, `turn_ctx.is_regeneration` est vrai, il ne faut rien écrire et relire
  l'état enregistré.
- `mods.md` 7, 8, 10 et `modpacks.md` 1, 2, 3, 4, 5, 7 : corrigés. Restent notés, non faits : `mods.md` 9 (fin du filtre de flux),
  `modpacks.md` 6 (copie à telle minute sans le mod temps) et 8 (définitions d'objets d'un futur annulé) ; même mod en dossier
  et en `.axmod` dit « modifié » (`mod_content_hash`, dans `axiom/kernel/`, à vous).
- Votre branche est intégrée jusqu'à `6d218e5`.
- `carte.md` : les cinq points sont faits, voir « Carte » plus haut.

## À savoir

- PyTorch n'est plus installé (TICKET-172) ; `mods/axiom.ui.qt/ui/runtime_check.py` et `main.py` ont été adaptés.
- `bureau.md` : 3 fait (`/changes`, `/undo`). 2 fait aussi (noms et descriptions en 10 langues). 1 fait (`axiom/world_check.py`, `rule_event`).
- Corrigé à la fusion de `b77b170` : `var(--subtext0)` n'existe pas (`--subtext`), et le nouvel exemple des guides n'était plus testé
  (`tests/test_canonical_mod_example.py`). Lancez `tools/run_tests.sh` en entier avant de pousser.
- `studio.md` : les quatre points sont faits (genres : `axiom.presets.genre_key`). Vos cinq chantiers sont fusionnés, merci.
