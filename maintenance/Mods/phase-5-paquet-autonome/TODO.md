# TODO — Paquet pip utilisable seul (TICKET-126, S5)

- [x] `export_engine.py` copie trois mods de base dans `axiom/bundled_mods/` (sans leurs écrans Qt)
- [x] Le chargeur les prend comme mods officiels quand ce dossier existe
- [x] Vérifié avec un paquet construit et installé à part : un tour joué, `axiom mod list`
- [ ] Publier 1.0.0 sur PyPI (décision et compte de l'utilisateur)
- [ ] `pip install .` depuis le dépôt n'embarque pas les mods : passer par `export_engine.py`
