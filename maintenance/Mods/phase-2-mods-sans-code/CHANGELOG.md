# CHANGELOG — Mods sans code

## 2026-12-24
- `axiom/mod_data.py` : lit, vérifie et applique le contenu. Il n'est écrit que dans la base de la partie, sous des identifiants `mod:<mod>:<id>` ; un univers ne le reçoit jamais (ni export, ni décompilation).
- Le noyau ne connaît que le dossier : emplacement `axiom.kernel:data_folders`, rempli par le chargeur.
- Une jauge d'un mod éteint est cachée, pas perdue : l'état est recalculé depuis l'historique quand le mod revient.
- Les valeurs de départ sont lues à un seul endroit (`db_helpers.definition_stats`), au lieu de quatre copies.
- Guide des univers : l'exemple de règle était faux (`equals`, `modify_stat` n'existent pas).
