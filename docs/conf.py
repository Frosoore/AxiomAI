# Sphinx configuration for the documentation of Axiom Engine, the library.
# The documentation of the application is another site: docs/app/conf.py, which starts from this file.
#
# Build (from the repo root):
#   English : .venv/bin/sphinx-build -b html docs docs/_build/html/en
#   French  : .venv/bin/sphinx-build -b html -D language=fr docs docs/_build/html/fr
#
# Two ways to translate a page into French:
# - page.fr.md beside page.md: the whole page, written in French (the application, the index, the guide of the mods);
# - docs/locales/fr/LC_MESSAGES/*.po (gettext, managed with sphinx-intl) for the others.
# Anything not yet translated falls back to English.

import os
import sys

# Make the `axiom` package importable by autodoc (repo root).
sys.path.insert(0, os.path.abspath(".."))

from axiom import __version__  # noqa: E402

# -- Project information -----------------------------------------------------

project = "Axiom Engine"
author = "Pinpanicaille and Frosoore"
copyright = "2026, Pinpanicaille and Frosoore"  # noqa: A001
version = __version__
release = __version__

# -- General configuration ---------------------------------------------------

extensions = [
    "sphinx.ext.autodoc",
    "sphinx.ext.napoleon",       # Google-style docstrings (Args:/Returns:/Raises:)
    "sphinx.ext.intersphinx",
    "sphinx.ext.viewcode",
    "myst_parser",               # hand-written pages are Markdown
]

myst_enable_extensions = ["colon_fence", "deflist"]
myst_heading_anchors = 3  # links like page.md#a-title, as on GitHub

templates_path = ["_templates"]
exclude_patterns = ["_build", "app", "locales", "Thumbs.db", ".DS_Store",
    "**/*.fr.md", "*.fr.md",  # take the place of the English page: see _french_page
]

# Heavy runtime dependencies are mocked so the docs build anywhere (CI included)
# without installing chromadb / torch / the Gemini SDK.
autodoc_mock_imports = [
    "chromadb",
    "sentence_transformers",
    "rank_bm25",
    "google",
    "google.genai",
    "httpx",
    "requests",
    "tomlkit",
]

autodoc_member_order = "bysource"
autodoc_typehints = "description"

intersphinx_mapping = {
    "python": ("https://docs.python.org/3", None),
}

# -- Internationalisation ----------------------------------------------------

language = "en"
locale_dirs = ["locales"]
gettext_compact = False  # one .po file per source document

# -- HTML output -------------------------------------------------------------

html_theme = "furo"
html_title = "Axiom Engine"
html_static_path = ["_static"]
html_css_files = ["custom.css"]

# The language switcher partial (docs/_templates/sidebar/language.html) links
# the current page to its twin in the other language: /en/... <-> /fr/...
html_theme_options = {
    "source_repository": "https://github.com/Frosoore/AxiomAI",
    "source_branch": "main",
    "source_directory": "docs/",
    "sidebar_hide_name": False,
}

# The link to the other documentation (docs/_templates/sidebar/spaces.html).
html_context = {"space": "engine"}

html_sidebars = {
    "**": [
        "sidebar/brand.html",
        "sidebar/spaces.html",
        "sidebar/language.html",
        "sidebar/search.html",
        "sidebar/scroll-start.html",
        "sidebar/navigation.html",
        "sidebar/scroll-end.html",
    ]
}


def _french_page(app, docname, content):
    """In French, page.fr.md is read in place of page.md when it exists."""
    from pathlib import Path

    twin = Path(app.srcdir) / f"{docname}.fr.md"
    if app.config.language == "fr" and twin.is_file():
        content[0] = twin.read_text(encoding="utf-8")


def setup(app):
    app.connect("source-read", _french_page)
