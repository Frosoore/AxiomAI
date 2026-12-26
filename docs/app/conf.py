# Sphinx configuration for the documentation of Axiom AI, the application.
#
# Build (from the repo root):
#   English : .venv/bin/sphinx-build -b html docs/app docs/_build/html/app/en
#   French  : .venv/bin/sphinx-build -b html -D language=fr docs/app docs/_build/html/app/fr
#
# Everything comes from the documentation of the engine (docs/conf.py), except what is below.
# Every page has its French twin, page.fr.md. Links to the engine are whole addresses: it is another site.

import os
import sys

_docs = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(_docs))  # for the version of axiom
_engine = os.path.join(_docs, "conf.py")
with open(_engine, encoding="utf-8") as _file:
    exec(compile(_file.read(), _engine, "exec"))

project = html_title = "Axiom AI"
extensions = ["myst_parser"]
locale_dirs = []
templates_path = ["../_templates"]
html_static_path = ["../_static"]
html_theme_options = {**html_theme_options, "source_directory": "docs/app/"}  # noqa: F821
html_context = {"space": "app"}
