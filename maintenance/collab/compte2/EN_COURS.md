# En cours — compte 2

Branche : `claude/compte2-mods-interface` (partie de `5b3d74d`). La branche de session proposée portait le même nom que
celle du compte 1 : une branche séparée évite d'y pousser par erreur.

Faits : bureau (TICKET-157) et carte (TICKET-171, écrans), voir `rapports/bureau.md` et `rapports/carte.md`.
En cours : fin des chantiers 1 et 2 (guides des mods, au plus trois exemples `community.*`, créateur de mods IA), puis
chantier 5 (studio plus simple, mots, bouton Retour, fin Hardcore, volume).
Fichiers touchés : `axiom/kernel/`, `mods/axiom.ui.qt`, `mods/axiom.ui.web`, `mods/axiom.mod_creator`, `mods/community.*`,
`axiom/mod_groups.py`, `axiom/player_map.py`, guides des mods, `maintenance/collab/compte2/`.

Tests de départ : 1 941 réussis, 2 échecs, les deux déjà connus (`test_never_raises_on_unwritable_library`,
`test_update_turn_narrative`).
