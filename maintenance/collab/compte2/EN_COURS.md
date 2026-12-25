# En cours — compte 2

Branche : `claude/compte2-mods-interface` (partie de `5b3d74d`). La branche de session proposée portait le même nom que
celle du compte 1 : une branche séparée évite d'y pousser par erreur.

Chantiers en cours : 1 (mods tarabiscotés, TICKET-167) et 2 (modpacks, TICKET-170).
Fichiers touchés : `axiom/kernel/`, `mods/axiom.ui.qt`, `mods/axiom.ui.web`, `mods/axiom.mod_creator`, `mods/community.*`, guides des mods, `maintenance/collab/compte2/`.

Bureau (TICKET-157) et carte : premières maquettes refusées par l'utilisateur. Nouvelle demande : garder le style actuel,
s'inspirer du site, menus plus clairs, aucune fonction perdue. **Direction validée le 25/12/2026** : le compte 2 refait les écrans de
`mods/axiom.ui.qt/ui/` (thème dans `main.py`, accueil, nouvelle partie, jeu, réglages, studio, mods, carte).
Déjà touché au bureau : `hub_view.py` (dossier de données choisi ignoré par l'accueil), `settings_dialog.py`,
`tabletop_view.py`.

Tests de départ : 1 941 réussis, 2 échecs, les deux déjà connus (`test_never_raises_on_unwritable_library`,
`test_update_turn_narrative`).
