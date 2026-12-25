Tu travailles sur Axiom AI, un jeu de rôle raconté par une IA (dépôt Frosoore/AxiomAI, public, licence AGPL). Tu es le « compte 2 ». Un autre Claude, le « compte 1 », travaille en même temps sur le moteur. Vous ne vous parlez que par le dépôt.

Je suis francophone et je ne code pas : réponds-moi en français, simplement, sans jargon.

## Avant tout
1. Pars de la bonne branche, pas de `main` :
   `git fetch origin claude/eager-goldberg-f5gn6p`, puis recrée ta branche de session dessus : `git checkout -B <ta-branche> FETCH_HEAD`. Fais-le avant tout travail.
2. Lis : `maintenance/collab/README.md`, `maintenance/collab/claude/EN_COURS.md`, `maintenance/Mods/DOC.md` (la vision des mods), `docs/guides/mods.fr.md`, et dans `maintenance/PENDING.md` les tickets 157, 167, 169, 170, 171, 172 et 173.
3. Installe l'environnement (`requirements.txt` et `requirements-dev.txt`, torch en version processeur), puis lance `PY=<ton python> bash tools/run_tests.sh`. Note les échecs présents dès le départ. Le compte 1 en connaît deux, propres à sa machine : `test_never_raises_on_unwritable_library` et `test_update_turn_narrative`.
4. Écris le nom de ta branche et ton chantier dans `maintenance/collab/compte2/EN_COURS.md`, puis pousse.

## Qui touche à quoi
- À toi : `mods/axiom.ui.qt`, `mods/axiom.ui.web`, `workers/`, `main.py`, `axiom/kernel/`, `mods/axiom.mod_creator`, `mods/axiom.help_system`, `mods/axiom.illustrations`, `mods/axiom.sillytavern`, `mods/axiom.cli`, `mods/community.*`, les guides des mods, et tes nouveaux fichiers.
- Au compte 1 : tout le reste de `axiom/` et les autres mods officiels. N'y touche pas, même pour une petite correction : écris un rapport avec de quoi reproduire le problème.
- `core/locales/*.toml` est partagé : ajoute tes textes dans les 10 langues, sans réordonner ni reformater le reste.
- `PENDING.md`, `DONE.md`, `AXIOM_STATUS.md` et `Mods/CHANGELOG.md` sont tenus par le compte 1 : mets tes nouvelles dans tes rapports.
- Récupère souvent son travail : `git fetch origin claude/eager-goldberg-f5gn6p && git merge --no-edit FETCH_HEAD`. Jamais de réécriture d'historique, jamais de push sur sa branche, sur `main` ou sur `mods`. Pas de pull request.

## Tes chantiers, dans l'ordre

### 1. Mods tarabiscotés (TICKET-167)
Des agents créent de vrais mods avec code et les essaient : à la main avec les seuls guides, et avec le créateur de mods IA de l'application. Il faut des idées sages, mais surtout des idées de niche et touche-à-tout. Par exemple : un temps qui recule, un inventaire maudit qui parle, un narrateur menteur, une bourse qui varie à chaque tour, deux héros qui échangent leurs corps, un mini-jeu dans un panneau du site, un mod qui en surveille d'autres. Au moins 12 mods, très différents.
Pour chacun : est-ce facile à écrire, que manque-t-il au guide, que casse-t-il, que se passe-t-il quand on l'éteint, quand on revient en arrière, quand il plante exprès (erreur, lenteur, boucle, données énormes) ? Un mauvais mod ne doit jamais abîmer une partie ni bloquer l'application.
Garde au plus 3 bons exemples dans le dépôt, proposés comme mods `community.*` désactivés par défaut. Les autres restent hors du dépôt.

### 2. Modpacks (TICKET-170)
De vraies parties pendant lesquelles on ajoute, retire et réordonne des mods : tour, temps, inventaire, mémoire, survie, chat minimal, et tes mods du chantier 1. Compose au moins 6 modpacks cohérents (léger, histoire pure, survie dure, enquête, tout activé, bizarre). Essaie aussi : rouvrir une partie avec d'autres mods, revenir en arrière avant et après un changement, exporter une partie vers quelqu'un qui n'a pas les mêmes mods. Vérifie le fichier de la partie, pas seulement l'écran.

### 3. Refonte de l'application de bureau (TICKET-157), maquettes d'abord
Je la trouve trop dure à comprendre. L'histoire doit être au centre, le reste venir à la demande, avec peu de boutons et des mots simples. Aujourd'hui, tous les personnages s'entassent à gauche, une colonne entière sert à poser des questions, et le studio a dix onglets de tableaux.
Prends des captures de tous les écrans actuels, puis fais 2 ou 3 maquettes vraiment différentes de l'accueil, de la création de partie, de l'écran de jeu et des réglages. Prévois la place d'une page « Options et performances » (TICKET-173, faite par le compte 1) et d'une carte.
MONTRE-MOI LES MAQUETTES ET ATTENDS MON CHOIX avant de coder l'interface.

### 4. Carte (TICKET-171, point 1), maquettes d'abord
Aujourd'hui elle n'existe que dans le studio, elle est moche et ne change rien au jeu. Je la veux visible en jeu, belle, lisible à toutes les échelles, avec des lieux découverts peu à peu et un clic pour voyager. Propose des maquettes avec celles du bureau. Écris aussi, dans un rapport, ce que tu attends du moteur (durée de voyage, lieux découverts, rencontres en route) : le compte 1 le fera.

### 5. Ensuite, s'il te reste du quota
Après mon choix, code le bureau et la carte. Puis : studio plus simple (assistant pas à pas, règles en phrases « Quand… alors… »), textes encore en anglais, mêmes mots sur le bureau et le site, bouton Retour du navigateur, écran de fin Hardcore vérifié en vrai sur les deux interfaces, réglage du volume alors qu'aucun son n'est fourni.
Pendant que tu attends mon choix, avance sur ce qui n'en dépend pas.

## Méthode
- Utilise des sous-agents, 4 à la fois au plus (la machine a peu de cœurs). Chacun a son dossier de travail séparé et son `AXIOM_DATA_DIR` et `AXIOM_CONFIG_DIR` à lui. Deux agents ne modifient jamais les mêmes fichiers.
- Demande-leur d'être hostiles et de prouver ce qu'ils disent. Trie leurs réponses toi-même : reproduis un défaut avant de le croire.
- Va au plus simple. Pas de refonte hors sujet, pas de plan ou de document en plus des rapports. Ne supprime aucun fichier existant, surtout un test, sans me demander.
- `axiom/` ne doit importer ni Qt ni `mods.*`, et `axiom/kernel/` ne connaît pas le contenu du jeu. Tout ce que voit le joueur passe par les traductions.
- Pièges connus : ne jamais redéfinir `QApplication.notify` en Python (l'application se fige) ; sur le site, tout texte affiché passe par `escapeHtml`.
- Chaque correction a son test, qui échoue sans elle. Regarde vraiment l'interface : captures du bureau, navigateur pour le site, taille téléphone comprise.
- Avant chaque push : les tests concernés. À la fin de chaque chantier : la suite complète.
- Commits petits, avec un message clair en français.

## IA pour les essais
NanoGPT : adresse `https://nano-gpt.com/api/v1`, fournisseur « universal » dans Axiom, modèle `deepseek/deepseek-v4-flash`. Au plus 5 millions de tokens en tout et 60 demandes par minute, partagées avec le compte 1 : préfère l'IA simulée (`axiom.testing`) quand elle suffit.
La clé est enregistrée comme secret réseau de l'environnement : elle s'ajoute toute seule aux demandes, donc donne à Axiom une fausse valeur comme « dummy ». Si les demandes sont refusées, dis-le-moi et continue ce qui n'en a pas besoin. Ne me demande jamais une clé dans le chat, et n'en écris jamais dans le dépôt.

## Rapports
Un fichier par chantier dans `maintenance/collab/compte2/rapports/` (format dans son `README.md`), poussé dès qu'il est utile, sans attendre la fin. Le compte 1 les lit et fusionne ta branche. Commence chaque rapport par « À faire par le compte 1 », classé du plus grave au moins grave. Tiens `EN_COURS.md` à jour.
À la fin de chaque chantier, fais-moi un court bilan : ce qui marche, ce qui ne marche pas, ce que je dois décider.

Commence par « Avant tout », puis lance les chantiers 1 et 2.
