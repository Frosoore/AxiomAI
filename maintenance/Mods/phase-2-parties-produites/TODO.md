# TODO — Tests de parties produites par des tours, et ce qu'ils ont montré

- [x] `tests/test_golden_produced.py` : faits, croyances, profils, `ctx.store`, `ctx.journal`, événements programmés et objets imbriqués, tous produits par des tours, comparés après retour en arrière, copie et export
- [x] Bug trouvé : ranger un objet dans un contenant lui-même rangé créait un deuxième contenant
- [x] `axiom.living_memory` : un texte modifié ou régénéré fait oublier les faits de l'ancien, puis il est relu
- [x] La frise est lue par le mod `axiom.time`, plus en SQL direct (Qt et web)
- [x] Web : prévient quand la copie de secours a échoué avant un retour en arrière
- [ ] Un texte modifié juste avant de quitter le jeu n'est pas relu au lancement suivant (ses anciens faits sont bien retirés)
- [ ] Un fait corrigé à la main est perdu si le texte de son tour est modifié ensuite
- [x] Essai des applications web et terminal avec une fausse IA (tours, régénération, modification, mémoire, retour en arrière, mods éteints et rallumés, mode Compagnon) : a révélé TICKET-150 et 151
- [ ] Même essai sur l'application Qt et avec une vraie IA
