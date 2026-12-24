# CHANGELOG — Noyau neutre

## 2026-12-24
- `ArbitratorResult` s'appelle `TurnResult` ; `axiom/turn_result.py` devient `axiom/turn_contract.py`.
- Les hooks `execute_step`, `regenerate_step` et `collect_intents` reçoivent un `TurnStepContext` (sous-classe de `KernelStepContext`, mêmes champs). `config`, `aux_llm` et `on_status` y sont des champs, plus des clés d'`extras`.
- `axiom.kernel.generate_mod` et `apply_generated_mod` deviennent le service `mod_creator`. Sans ce mod, la ligne de commande et le Web disent lequel activer.
- Garde : `test_kernel_package_is_neutral`.
