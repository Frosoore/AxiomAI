"""axiom.bundles — the universes shipped with Axiom, copied into the library (TICKET-062).

The repository ships ready-to-play universes as sources under `universes/<name>/`; the
pip package carries them in `axiom/bundled_universes/` (see `export_engine.py`). The
desktop and web applications and `axiom play` copy each one into the player's library,
where the normal discovery (`axiom.library.discover_universes`) compiles it on demand.

Each bundle is offered ONCE ever, tracked in a marker file (name and content hash): a
player who deletes a universe must not get it back on every launch, and an existing
folder of the same name is never overwritten. Two exceptions: a copy nobody changed and
nobody plays follows the new version of the bundle; a copy without any player character
receives the bundled one.
"""

from __future__ import annotations

import shutil
import tomllib
from pathlib import Path

from axiom.compile import CACHE_DB_NAME, CACHE_DIRNAME, hash_directory
from axiom.logger import logger
from axiom.paths import get_config_dir, get_universes_dir

_ENGINE = Path(__file__).resolve().parent
_PACKAGED = _ENGINE / "bundled_universes"
BUNDLED_ROOT: Path = _PACKAGED if _PACKAGED.is_dir() else _ENGINE.parent / "universes"
_SOURCE_MARKER = "universe.toml"

# The compile cache is rebuilt by discovery on the user's machine; .git would
# be the repo's own metadata.
_EXCLUDED_TOP_LEVEL = (CACHE_DIRNAME, ".git")

# Contents of Myria as shipped before the marker kept a hash.
_SHIPPED_BEFORE = frozenset({
    "89676f6c944504af5346c5ebfc91d258c1507cf5e0e74d26041f2439ee5274e3",
    "539cda60067d1add7686130e4d307ad64c70d001cf841540bafe9b5ea7c1cc69",
    "34b993edfd359b4c022411ca53581873e7f1c46a16493787a396eab184b7d33f",
    "b4c7e615cebf4dce05580ac4a4e077b646fa4f6eef36efd9b9a998df0416b445",
    "61e318c04d26ab751e535e48466a81f9bf92b9b178be3a5cb4e868960b40bedf",
    "4e0e239f525e0da23973a274c083deccbe1b65a28b2d48855a800e0648e89014",
    "a9cfa18616512f96b775c5e88ca80d13f2ec9c6d0c4ffaf349ce1e2869cdc776",
    "f4b03dbe1d96f3f52ec90bc3f33cb2abe137792489875284fb34fcceed9368f3",
    "5714bb06a13627bc30d4dbab7d3c04934c2000645a7ffd884e838051d6e711e3",
    "a0474b0db3167ce9e14226020f32d33212fadb2520dfab419e25fe323559f56a",
    "b1ac3f80b10d4945e71435f88f2bf02fdb8496f584a6ea42be77d8e4f108c7d6",
})


def _add_missing_player(src: Path, dest: Path) -> None:
    """Give its player character to a copy installed before the bundle had one.

    Only that file is added, and only to a copy of the same universe (it has the
    starting place) where nobody defined a player.
    """
    try:
        player = src / "entities" / "player.toml"
        places = dest / "locations" / "map.toml"
        if not player.is_file() or not places.is_file():
            return
        start = tomllib.loads(player.read_text(encoding="utf-8"))["stats"]["Location"]
        known = tomllib.loads(places.read_text(encoding="utf-8")).get("locations", [])
        if start not in [place.get("location_id") for place in known]:
            return
        for path in (dest / "entities").glob("*.toml"):
            if tomllib.loads(path.read_text(encoding="utf-8")).get("entity_type") == "player":
                return
        target = dest / "entities" / "player.toml"
        if not target.exists():
            target.parent.mkdir(exist_ok=True)
            shutil.copy2(player, target)
            logger.info("Player character added to the universe '%s'.", dest.name)
    except Exception as exc:  # noqa: BLE001 — a broken copy must not stop the others
        logger.warning("Player character not added to '%s': %s", dest, exc)


def _copy(src: Path, dest: Path) -> None:
    shutil.copytree(src, dest, ignore=shutil.ignore_patterns(*_EXCLUDED_TOP_LEVEL))


def _follow_new_version(src: Path, dest: Path, shipped: str) -> bool:
    """Replace a copy that nobody changed and nobody plays by the bundle of today."""
    from axiom.savestore import list_saves

    if not (dest / _SOURCE_MARKER).is_file() or (dest / ".git").exists():
        return False
    mine = hash_directory(dest)
    if mine == hash_directory(src) or not (mine == shipped or mine in _SHIPPED_BEFORE):
        return False
    if list_saves(dest / CACHE_DIRNAME / CACHE_DB_NAME):
        return False
    fresh = dest.with_name(f".{dest.name}.new")
    shutil.rmtree(fresh, ignore_errors=True)
    _copy(src, fresh)
    old = dest.with_name(f".{dest.name}.old")
    shutil.rmtree(old, ignore_errors=True)
    dest.rename(old)
    fresh.rename(dest)
    shutil.rmtree(old, ignore_errors=True)
    logger.info("Universe '%s' updated to the version shipped with Axiom.", dest.name)
    return True


def install_bundled_universes(
    bundle_root: str | Path = BUNDLED_ROOT,
    library_dir: str | Path | None = None,
    marker_file: str | Path | None = None,
) -> list[str]:
    """Copy each bundled universe into the library, once ever per bundle.

    Never raises: a problem with the bundled content must not prevent the
    app from starting (warning logged instead).

    By default the library and the configuration folder of the application are used.

    Returns:
        The names of the universes actually installed by this call.
    """
    bundle_root = Path(bundle_root)
    library_dir = Path(library_dir or get_universes_dir())
    marker_file = Path(marker_file or get_config_dir() / "installed_bundles.txt")
    installed: list[str] = []

    try:
        if not bundle_root.is_dir():
            return installed

        offered: dict[str, str] = {}  # name -> content hash when it was copied
        if marker_file.is_file():
            for line in marker_file.read_text(encoding="utf-8").splitlines():
                name, _, content = line.strip().partition("\t")
                if name:
                    offered[name] = content

        for src in sorted(p for p in bundle_root.iterdir() if p.is_dir()):
            if not (src / _SOURCE_MARKER).is_file():
                continue
            dest = library_dir / src.name
            if src.name in offered:
                try:
                    if _follow_new_version(src, dest, offered[src.name]):
                        offered[src.name] = hash_directory(dest)
                except Exception as exc:  # noqa: BLE001 — the old copy still works
                    logger.warning("Universe '%s' not updated: %s", src.name, exc)
                _add_missing_player(src, dest)
                continue
            _add_missing_player(src, dest)
            # Existing or just installed: either way, never offer it again.
            offered[src.name] = ""
            if dest.exists():
                logger.info(
                    "Bundled universe '%s' not installed: '%s' already exists.",
                    src.name, dest,
                )
            else:
                _copy(src, dest)
                offered[src.name] = hash_directory(dest)
                installed.append(src.name)
                logger.info("Bundled universe '%s' installed in the library.", src.name)

        marker_file.parent.mkdir(parents=True, exist_ok=True)
        marker_file.write_text(
            "".join(f"{name}\t{content}".strip() + "\n" for name, content in sorted(offered.items())),
            encoding="utf-8",
        )
    except Exception as exc:  # noqa: BLE001 — le démarrage ne doit jamais en mourir
        logger.warning("Bundled universe installation failed: %s", exc)

    return installed
