# DOC — Audit Fixes Lot 1 (Crashs & corruption de données)

## Objectif
Corriger les crashs garantis et les corruptions/fuites de données identifiés lors de l'audit code-first du 2026-11-21 sur la branche `mods` (`dcfbb27`) :
- Moteur de règles (`axiom.world`), expiration de modificateurs (`core.stat_dynamics`), signature `axiom.cli`.
- Cycle de vie `Session` (migrations après bootstrap, `logger` snapshot, `self._llm`, synchronisation `vector_memory` ↔ `axiom.rag`).
- Cache BM25 périmé après `rollback`/`sync_lore`/`update_turn_narrative` (`axiom/memory.py`).
- Auto-canonize atomique via `guarded_write` et `origin_turn` réel (`axiom/canonize.py`, `axiom/session.py`).
- `Mental_Models` : `import sqlite3` manquant et purge des résumés anachroniques au rewind/fork.
- Saves séparées au fork (`fork_save_separated` dans `axiom/savestore.py`, branché sur Web et CLI) et nettoyage `Mod_KV`.
- Correctifs UI Qt : `import json` (`tabletop_view.py`) et chemin audio (`ambiance_manager.py`).
