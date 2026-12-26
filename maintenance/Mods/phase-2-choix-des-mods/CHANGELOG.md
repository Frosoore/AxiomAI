# CHANGELOG — Choix des mods au premier lancement

## 2026-12-24
- `loader.choose_mods(config, "all" | "minimal")` : une seule logique pour les trois interfaces. Le premier lancement se reconnaît à l'absence du fichier de réglages, que le choix crée.
- « Un par un » ouvre le gestionnaire de mods avec tout activé. Fermer la fenêtre du bureau vaut « tout ».
- Le chat minimal n'est jamais forcé : il prend le relais quand aucun mod de tour n'est actif, et se retire ensuite.
- Visite guidée du bureau : montrée une seule fois, après le choix (avant : à chaque lancement tant qu'aucun réglage n'était enregistré).
- `axiom/rules.py` : une condition sur une stat absente est fausse, quel que soit le comparateur. Avant, elle valait 0.
