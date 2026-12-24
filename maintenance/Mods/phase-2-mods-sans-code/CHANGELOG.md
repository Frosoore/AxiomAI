# CHANGELOG — Mods sans code

## 2026-12-24
- `axiom/mod_data.py` : lit, vérifie et applique le contenu. Il n'est écrit que dans la base de la partie, sous des identifiants `mod:<mod>:<id>` ; un univers ne le reçoit jamais (ni export, ni décompilation).
- Le noyau ne connaît que le dossier : emplacement `axiom.kernel:data_folders`, rempli par le chargeur.
- Une jauge d'un mod éteint est cachée, pas perdue : l'état est recalculé depuis l'historique quand le mod revient.
- Les valeurs de départ sont lues à un seul endroit (`db_helpers.definition_stats`), au lieu de quatre copies.
- Guide des univers : l'exemple de règle était faux (`equals`, `modify_stat` n'existent pas).
- **Personnages, lieux, objets, événements** (TICKET-152) : `data/entities/`, `locations/map.toml`, `items/`, `events/`.
  Ils gardent leur identifiant (le narrateur les nomme par lui) ; la partie retient lesquels viennent d'un mod.
  Mod éteint : ses personnages sont cachés et reviennent tels quels, un objet possédé reste. Un univers modifié
  ensuite reprend ses identifiants ; un événement déjà arrivé n'arrive pas deux fois.
- `start` remplace l'endroit où commence le joueur ; un univers sans carte en reçoit une minimale.
- Le narrateur reçoit les objets décrits par l'univers ou un mod (avant : jamais, même ceux de Myria), et
  reconnaît un personnage par son nom, plus seulement par son identifiant.
