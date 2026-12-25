# Modpacks (TICKET-170)

Chaque défaut a été reproduit deux fois. IA simulée, quatre univers, six modpacks de 30 à 40 tours.

**En bref.** Mod installé, allumé ou éteint : rien ne s'abîme. Mod absent (désinstallé, partie reçue) ou plus vieux que la
partie : sa table SQL ne suit plus.

## À faire par le compte 1

1. **Partie bloquée après un retour en arrière sans le mod** (bloquant). Dix tours avec un mod qui a une table
   `step_keyed_table` (clé partie + tour), désinstaller, revenir au tour 5, réinstaller. Obtenu : la table garde les tours 6 à
   10, le tour 6 échoue toujours (`UNIQUE constraint failed`). `axiom/storage_registry.py`, `execute_rewind`, ne connaît que
   les tables des mods installés. Correction : écrire dans la partie la description des tables de chaque mod utilisé, et s'en
   servir quand il est absent.
2. **Partie partagée avec quelqu'un qui n'a pas le mod** (gênant, données fausses). Après un retour et deux tours chez lui, la
   table revient avec un futur annulé et des doublons ; copies et doubles gardent ces lignes sous l'ancien identifiant de
   partie. Même correction ; aussi `savestore.py`, `_reassign_save_id`.
3. **Mod remplacé par une version plus ancienne** (gênant, perte de données). La copie perd les colonnes ajoutées par la
   nouvelle version, sans un mot (`axiom/schema.py:976`). Avertir, et copier les colonnes réelles.
4. **Export `save_state.toml`** (gênant). Après import, les événements déjà arrivés se rejouent tous au premier tour ; faim,
   carnets et données des mods disparaissent sans message (`axiom/saves.py:260`, `:323`). Marquer comme arrivés ceux dont
   l'heure est passée, et écrire en tête du fichier ce qu'il ne contient pas.
5. **L'avertissement « autre modpack » se trompe dans les deux sens** (gênant). La liste n'est écrite qu'à la création et à la
   copie (`axiom/savestore.py:267`, `:1215`) : un mod ajouté puis retiré n'est jamais signalé ; un mod éteint est dit
   « missing » ; le même mod en `.axmod` ou une mise à jour d'Axiom est dit « modified content ». Le joueur lit des
   identifiants et de l'anglais. Mettre la liste à jour en jouant, ne pas signaler le contenu des mods officiels, reprendre
   les mots de `describe_missing_mods`.
6. **Copie « à telle minute » après des tours sans le mod temps** (mineur) : elle s'arrête au dernier tour daté
   (`mods/axiom.time/storage.py:42-48`).
7. **Champs demandés pour rien** (mineur) : sans inventaire ou sans temps, les consignes exigent toujours `inventory_changes`
   et `elapsed_minutes` (`mods/axiom.turn/narrative_prompt.py:351`, `:519`).
8. **Objets d'un futur annulé** (mineur) : ils restent dans `Item_Definitions` après un retour en arrière.

## Corrigé par le compte 2 (`a848ab5`)

- **Même blocage après un retour en mode sans échec** (bloquant) : les tables des mods y sont déclarées sans exécuter leur code.
- **Allumer le chat minimal supprimait le moteur au lancement suivant** (gênant) : sans ordre choisi, un mod de secours passe
  après le vrai.

## À faire par le compte 2

- Ordre impossible réarrangé sans explication (mineur) ; la survie avance quand l'horloge est coupée : le dire (mineur).

## Les six modpacks

| Pack | Univers, tours | Consignes au tour 20 (caractères) | Calcul par tour hors IA |
|---|---|---|---|
| Léger (chat minimal) | Small_Repairs, 30 | 8 091 | 6 ms |
| Histoire pure | Myria, 30 | 38 792 | 27 ms |
| Survie dure | Kettle_Station, 40 | 29 874 | 33 ms |
| Enquête | Eleven_Minutes, 40 | 31 443 | 33 ms |
| Tout activé | Myria, 30 | 51 483 | 46 ms |
| Bizarre | Kettle_Station, 30 | 26 932 | 25 ms |

Tous se chargent, reviennent au tour 12 à l'identique et se rejouent sans panne.

## Pas essayé

Clics dans les fenêtres et les pages, vraie IA, `axiom.rag`, mods à patches, deux mods réclamant la même table.
