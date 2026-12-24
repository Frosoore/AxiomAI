# Sortir le tour du noyau

- Le tour vit dans `mods/axiom.turn/` : `arbitrator.py`, `narrative_prompt.py`, `prompt_sections.py`, `regenerate.py`, `main.py` (orchestration).
- Le noyau garde `axiom/turn_result.py` (ce qu'un pipeline rend) et `axiom/regenerate.py` (enregistrer la variante, garde d'époque).
- Un mod de tour fournit `axiom.kernel:execute_step` (jouer) et `axiom.kernel:regenerate_step` (réécrire : `step.result` = texte).
- Pas d'alias de compatibilité dans `axiom/` (D3) : `axiom.arbitrator` n'existe plus.
