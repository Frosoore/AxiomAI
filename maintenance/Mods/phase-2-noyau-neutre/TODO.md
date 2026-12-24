# TODO — Noyau neutre (TICKET-111, K12, C4)

- [x] Annulation : `axiom.errors.StepCancelled` (parente de `GenerationCancelled`)
- [x] Configuration : le noyau ne lit que `mod_settings`, par `axiom/kernel/settings.py`
- [x] `KernelStepContext` sans champ de JDR ; `TurnStepContext` et `TurnResult` dans `axiom/turn_contract.py`
- [x] Créateur de mods dans `mods/axiom.mod_creator/`
- [x] `pack_mod` dans `axiom/kernel/archive.py` (la boutique importait la ligne de commande)
