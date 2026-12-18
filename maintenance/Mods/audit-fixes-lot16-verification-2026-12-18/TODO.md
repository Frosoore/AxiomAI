# TODO — Lot 16 : vérification code-first du suivi + corrections (2026-12-18)

Source : audit du 2026-12-18 (tickets TICKET-128 → 138 dans `maintenance/PENDING.md`).

## Suivi
- [x] `ETAT_REEL.md` et `TODO.md` : statuts remis à l'état réel (K2 ⚠, K7/K9/M1/0a/TICKET-104 🟡, refs de lignes)
- [x] `PENDING.md` : tickets 128 → 138 ; `maintenance/README.md` : ligne du lot

## Corrections de code
- [x] TICKET-129 pt 1 : regenerate garde le mode de jeu de la save
- [x] TICKET-130 : inventaire — événement écrit seulement si l'application réussit, sinon indice de correction
- [x] TICKET-131 : croyances — l'ancien texte est gardé dans `history` et restauré au rewind/fork
- [x] TICKET-135 : web — `/api/mods/toggle` et mutations mémoire refusées (409) pendant un tour
- [x] TICKET-137 : température 0,7 explicite respectée (CLI : défauts `None` = réglages) ; docstrings `rollback_inventory` et `rollback_mental_models`
- [x] Tests de non-régression `tests/test_audit_fixes_lot16.py` (6/6)
- [x] Suite complète (3 lots CI)

## Non traité ici (décision utilisateur ou chantier à part)
- TICKET-128 (D2 : noyau qui nomme `axiom.minimal_chat`) — garde-fou §2 : s'arrêter et demander
- TICKET-129 pt 2 (sections construites sur l'état après le tour) ; pt 3 laissé tel quel (conforme DOC §6.1)
- TICKET-132/133/134 (features de spec manquantes), TICKET-136 (rattaché à TICKET-111)
- TICKET-138 (pollution de l'importeur entre tests, préexistante)
