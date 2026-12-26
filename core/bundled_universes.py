"""
core/bundled_universes.py

First-launch installation of the universes shipped with Axiom: the work is done by
`axiom.bundles`, shared with the command line.
"""

from axiom.bundles import BUNDLED_ROOT, install_bundled_universes

__all__ = ["BUNDLED_ROOT", "install_bundled_universes"]
