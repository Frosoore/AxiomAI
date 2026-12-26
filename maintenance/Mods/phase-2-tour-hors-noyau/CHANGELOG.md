# CHANGELOG — Sortir le tour du noyau

## 2026-12-24
- `axiom/arbitrator.py` déplacé dans `mods/axiom.turn/` ; `ArbitratorResult` isolé dans `axiom/turn_result.py`.
- Prompt de narration et ses blocs sortis de `axiom/prompts.py` → `narrative_prompt.py`. Cible de patch renommée : `mods.axiom.turn.narrative_prompt:build_narrative_prompt`.
- Régénération : hook `axiom.kernel:regenerate_step` (critique : les erreurs de l'IA remontent) fourni par `axiom.turn` et `axiom.minimal_chat` ; le noyau ne teste plus quel mod est actif. La copie du code d'insertion des sections est supprimée.
- Changement visible par les mods : à la régénération, les sections de mémoire suivent l'ordre déclaré, comme dans un tour (avant : ordre d'arrivée).
- Sans pipeline installé, régénérer lève `NoTurnPipelineInstalledError` au lieu d'utiliser un prompt du noyau.
- Tests : `tests/test_turn_out_of_kernel.py`, garde `test_kernel_holds_no_turn` ; imports adaptés dans les tests existants, aucun test supprimé.

## 2026-12-24 — review hostile (sous-agent), constats vérifiés puis triés
**Corrigé** :
- un seul pipeline écrit la variante (avant : tous étaient appelés, deux appels à l'IA) ;
- un résultat qui n'est pas du texte est refusé avant d'atteindre la sauvegarde ;
- message clair quand le pipeline installé ne sait pas régénérer ;
- les patches sont gelés pendant la régénération, comme pendant un tour ;
- un morceau de texte vide ne passe plus dans les filtres de flux (il pouvait désactiver un mod) ;
- réglages d'IA toujours remplis ; la régénération ne change plus le registre de mods actif ;
- exemple de patch : dépendance `axiom.turn` à déclarer, sinon échec selon l'ordre de chargement ; l'erreur le dit.

**Autres changements à la régénération, oubliés plus haut** : les sections de prompt suivent les règles strictes du
tour (position inconnue ou en majuscules, texte qui n'est pas une chaîne : le mod est désactivé et signalé, au
lieu d'être toléré) ; `content` n'est lu que si `text` est absent ; `axiom.minimal_chat` n'applique plus les
filtres `axiom.turn:*`.

**Écarté** : bump d'`axiom_api` ou de version (le système de mods n'est pas encore publié) ; petites duplications
antérieures. **Ticketé** : 147, 148, 149.
