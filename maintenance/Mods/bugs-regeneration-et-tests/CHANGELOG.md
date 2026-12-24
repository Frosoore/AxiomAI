# CHANGELOG — Bugs de régénération et fiabilité des tests

## 2026-12-24
- `TurnContext.is_regeneration` et `state_turn_id` : l'inventaire vient de la photo du tour précédent, la mémoire vivante s'arrête au tour précédent. Limite : une croyance mise à jour pendant le tour garde son nouveau texte.
- `strip_json_block` retire les blocs JSON clôturés et un objet final ; une accolade dans la prose ne coupe plus la suite.
- Une réponse vide de l'IA lève une erreur : l'ancienne variante reste affichée.
- `execute_step` et `regenerate_step` n'appellent que le dernier mod de l'ordre.
- `conftest.py` : après chaque test, remise en place du registre de mods, des données déclarées, des clés partagées et des générations en attente.
