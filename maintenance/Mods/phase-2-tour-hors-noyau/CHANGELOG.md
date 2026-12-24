# CHANGELOG — Sortir le tour du noyau

## 2026-12-24
- `axiom/arbitrator.py` déplacé dans `mods/axiom.turn/` ; `ArbitratorResult` isolé dans `axiom/turn_result.py`.
- Prompt de narration et ses blocs sortis de `axiom/prompts.py` → `narrative_prompt.py`. Cible de patch renommée : `mods.axiom.turn.narrative_prompt:build_narrative_prompt`.
- Régénération : hook `axiom.kernel:regenerate_step` (critique : les erreurs de l'IA remontent) fourni par `axiom.turn` et `axiom.minimal_chat` ; le noyau ne teste plus quel mod est actif. La copie du code d'insertion des sections est supprimée.
- Changement visible par les mods : à la régénération, les sections de mémoire suivent l'ordre déclaré, comme dans un tour (avant : ordre d'arrivée).
- Sans pipeline installé, régénérer lève `NoTurnPipelineInstalledError` au lieu d'utiliser un prompt du noyau.
- Tests : `tests/test_turn_out_of_kernel.py`, garde `test_kernel_holds_no_turn` ; imports adaptés dans les tests existants, aucun test supprimé.
