# Studio, mots, bouton Retour, fin Hardcore, volume (chantier 5)

## À faire par le compte 1

1. **Exemples en anglais dans les réglages d'IA** (mineur). `mods/axiom.providers/ui/providers_settings_tabs.py:58-63`, `:159`,
   `:161`, `:163`, `:371` : « e.g. gemini-flash-latest ». Attendu : l'exemple seul, sans « e.g. ». À faire.
2. **Genres des modèles de stats en anglais** (mineur). `axiom/presets.py` : « Slice of Life », « Goofy Ahh »… affichés tels
   quels dans le studio, bureau et site. À faire : une clé stable par genre, traduite par les interfaces.
3. **Modifier un mod avec l'IA en ligne de commande** (mineur). `creator.change_mod` existe ; `axiom mod generate` ne le propose pas.
4. **Mois sans nom** (corrigé, `core/localization.py`, `month_words`) : « Month 3 » est dit « mois 3, jour » dans les dix langues à
   l'écran. L'IA lit toujours l'anglais.

## Ce qui a changé

- **Créer un monde** : cinq questions, une à la fois (nom, monde, début, premier personnage, ce que le jeu compte). Seul le nom est
  nécessaire. Même contenu des deux côtés, écrit par `workers/new_world.py`. Sans premier texte, le site ouvre ensuite l'écriture par
  l'IA, déjà remplie avec les réponses.
- **Règles** : « Quand Santé ≤ 0, alors le personnage meurt », sur le bureau et maintenant sur le site, avec « toutes » ou « une seule
  suffit ». Cible et priorité sont dans « Avancé ». Le site gardait mais ne montrait pas les conditions groupées : elles se lisent.
- **Bouton Retour du navigateur** : ferme la fenêtre ouverte, puis ramène à l'accueil, avec les mêmes questions que les boutons de la
  page quand un travail n'est pas enregistré. Avant, il quittait Axiom.
- **Fin Hardcore** : le site montrait encore « Arrêter » derrière le message, le bureau une santé d'avant le coup et un message en
  anglais ; le bureau dit maintenant « Hardcore » à côté du tour.
- **Textes anglais** : infobulles du studio, catégories du savoir, messages du bas de la fenêtre, consigne du narrateur d'un nouveau
  monde. Recherche faite en marquant chaque traduction et en lisant tous les textes des fenêtres ouvertes.
- **Mêmes mots** : « Objets » et « Nouvelles » sur le bureau aussi.
- **Volume** : le curseur n'apparaît que si un son joue. Aucun son n'est fourni, il reste donc caché.

## Essayé, et marche

- Mort en Hardcore jouée jusqu'au bout avec l'IA simulée : bureau, site sur ordinateur et sur téléphone. Sauvegarde effacée, accueil.
- Assistant, règles et bouton Retour dans un vrai navigateur, ordinateur et téléphone, sans erreur de page.
- Tests : `tests/test_new_world.py`, `tests/test_web_clarity.py`, `tests/test_qt_studio.py`.

## Pas essayé

- Le bouton Retour dans Firefox et Safari ; un monde créé par l'assistant puis complété par une vraie IA.
- Écran du studio pour la vitesse, la durée des chemins et les rencontres de `map.toml` : pas fait, ces réglages s'écrivent dans le fichier.
