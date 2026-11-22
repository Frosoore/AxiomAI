# DOC — Mods UI (Web Mod Manager + Ordre Qt) & Audit/Complétion Mode Web

## Objectif
1. **Qt `ModsDialog`** : exposer l'ordre de chargement utilisateur (`get_user_mod_order` / `set_user_mod_order`) et les conflits de slots exclusifs (`plan_modpack().exclusive_conflicts`) conformément à `DOC.md §8`.
2. **Web Mod Manager** : offrir dans le navigateur (`main_web.py` + `web/`) un gestionnaire de mods complet (liste, recherche, filtres, activation/désactivation, ordre de priorité, conflits, détails, statut runtime).
3. **Fiabilisation & complétion du mode Web** : auditer de bout en bout `main_web.py`, `web/index.html`, `web/app.js` et `web/style.css` pour corriger les désalignements API, bugs JS/DOM, failles de sécurité et lacunes de mod-gating.
