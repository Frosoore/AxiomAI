---
name: project-mods-system
description: Chantier « système de mods » (.axmod) — vision validée 2026-09-26, codé, pas fusionné ; où lire, décisions clés, ordre imposé
metadata:
  type: project
---

Axiom devient **« noyau minimal + mods »** (modèle Minecraft Fabric/Forge + load order Skyrim) : le
tour de jeu, les UI, les providers, la mémoire… deviennent des mods ; le noyau ne connaît ni le JDR,
ni les LLM, ni les UI. Vocabulaire : **« mod »**, fichier **`.axmod`**.

Tout est dans `maintenance/Mods/` : `DOC.md` (référence : vision §1, **garde-fous D1→D17 §2**,
feuille de route §13, registre des décisions §14), `CRITIQUE.md`, `ARBITRAGE.md`, `TODO.md`.

**Why:** l'utilisateur veut que la doc empêche toute dérive vers un système moins bien (noyau qui
grossit, mods officiels privilégiés, profondeur sacrifiée, sécurité/résilience ajoutées alors qu'elles
sont explicitement écartées).

**How to apply:**
- Lire `maintenance/Mods/DOC.md` en entier avant de toucher au tour, au rewind, aux saves ou à la config.
- Ordre acté : bugs TICKET-100→105 d'abord, puis **phase 0 « assainir le moteur »** (harnais golden
  step, fin de tour dans `Session`, rewind unique + registre des données de save, tour transactionnel,
  config/schéma ouverts, découpage de `process_turn`) **avant** tout chargeur de mods.
- Non-objectifs assumés : pas de sécurité/sandbox, pas de résilience des saves, pas de trieur imposé.
- Pendant le découpage du tour : propriétaire unique de `arbitrator.py`/`session.py` (à caler avec
  Frosoore, cf. [[project-parallel-dev-handover]]).

**Mise à jour 2026-10-03 :** Frosoore a implémenté le chantier sur la branche `mods` (4 commits,
TODO « tout ✅ »). Revue par 4 agents → `maintenance/Mods/review-2026-10-03/0-SYNTHESE.md` :
direction bonne mais **pas mergeable** — « tour = mod » est une façade (`arbitrator.py` resté dans
le noyau), le noyau dépend des mods via proxys, régressions (boucle de correction, erreurs masquées,
fork qui perd la mémoire living), licence des mods tranchée sans le propriétaire. ⚠ Les tests mods
écrivent dans la vraie `~/.config/AxiomAI/settings.json` (fixture n'isole pas la config).

**Mise à jour 2026-10-03 (soir) :** audit réel + corrections (`audit-reel-2026-10-03/`) puis **vrai
déplacement** (`phase-2-vrai-deplacement/`, décisions : 5 fonctionnalités + satellites dans leurs mods,
`arbitrator.py` reste au noyau ; données d'un mod décoché gérées par son seul `storage.py` ;
`axiom.providers` seule source d'IA ; safe mode = interfaces + chat minimal + fournisseur). Suite
1 300 ✅. Restent : K12 (noyau neutre), C3/C4, licence, D-6, M2 complet, lanceurs à la racine (M7).

**Mise à jour 2026-12-24 :** le tour est sorti du noyau (`phase-2-tour-hors-noyau/`), ce qui **remplace** la
décision « `arbitrator.py` reste au noyau » : arbitre, prompt de narration et régénération sont dans
`mods/axiom.turn/` ; le noyau garde `axiom/turn_contract.py` et le stockage des variantes. Le mod de
secours se déclare dans son `mod.toml` (`fallback_for`), le noyau ne nomme plus `axiom.minimal_chat`
(TICKET-128, `phase-2-repli-generique/`).

**Mise à jour 2026-12-24 (nuit) :** tickets 107, 111, 113, 120, 124, 126, 127, 132, 133, 134, 136, 145, 146 et 147
faits (détail : dossiers `phase-2-*` et `phase-5-paquet-autonome/`). Le noyau n'importe plus que lui-même ; tables,
onglets Qt et mode Compagnon appartiennent aux mods ; activation à chaud ; `ctx.journal` ; `[schema]` ; partie de
test automatique (`axiom mod test`). Relecture hostile triée dans `phase-2-relecture-nuit/`. Décisions laissées à
l'utilisateur : licence des mods, store, D-6, publication PyPI, purge des copies de secours. Jamais essayé avec une vraie IA.

**Décisions du 2026-12-24 (pinpanicaille) :** fusion dans `main` seulement quand tout est fini et relu, essais réels à ce
moment-là ; mods en AGPL obligatoire pour le moment ; store sur son serveur, plus tard ; PyPI après la fusion ; interfaces à
refaire à terme (TICKET-157).
Commit et push libres sur la branche de session (feu vert permanent) ; jamais `main` ni `mods` sans accord. Multijoueur gelé jusqu'à la fin des mods.
