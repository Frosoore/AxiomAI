# TODO — Sortir le tour du noyau (M2)

Décision utilisateur (2026-12-24) : le tour sort du noyau **avant** la fusion de `mods` dans `main`.

- [x] `axiom/arbitrator.py` → `mods/axiom.turn/arbitrator.py`
- [x] Prompt de narration (`build_narrative_prompt` et ses blocs) → `mods/axiom.turn/narrative_prompt.py`
- [x] Contrat de résultat (`ArbitratorResult`) seul dans le noyau : `axiom/turn_result.py`
- [x] Régénération : hook `axiom.kernel:regenerate_step`, chaque pipeline fournit la sienne ; le noyau ne garde que le stockage des variantes
- [x] Garde de test : le noyau ne contient plus ni le tour ni le prompt de narration
- [x] Suite complète (3 lots) + paquet moteur sans import interdit
- [x] Docs : cible de patch renommée, `ARCHITECTURE.md`, `DOC.md` §14, `ETAT_REEL.md`, `TODO.md`

Reste hors de cette étape : TICKET-111 (noyau neutre), TICKET-128 (`minimal_chat` nommé dans `loader.py`), TICKET-136 (tables), TICKET-145 (Héros).
