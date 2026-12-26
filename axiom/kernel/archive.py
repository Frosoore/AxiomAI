"""axiom/kernel/archive.py

Builds `.axmod` archives."""

from __future__ import annotations

from pathlib import Path
import zipfile

from axiom.kernel.manifest import parse_manifest_file
from axiom.logger import logger


def pack_mod(
    mod_dir: Path | str,
    output_path: Path | str | None = None,
) -> Path:
    """Compile a mod directory into a .axmod (ZIP) archive.

    Validates mod.toml using parse_manifest_file before packing.
    If output_path is not specified, defaults to dist/mods/{id}-{version}.axmod.
    """
    src_dir = Path(mod_dir).resolve()
    if not src_dir.is_dir():
        raise FileNotFoundError(f"Mod directory does not exist: {src_dir}")

    manifest_file = src_dir / "mod.toml"
    if not manifest_file.is_file():
        raise FileNotFoundError(f"Missing mod.toml in {src_dir}")

    manifest = parse_manifest_file(manifest_file)

    if output_path is None:
        dist_dir = Path.cwd() / "dist" / "mods"
        dist_dir.mkdir(parents=True, exist_ok=True)
        dest = dist_dir / f"{manifest.id}-{manifest.version}.axmod"
    else:
        dest = Path(output_path)
        if dest.is_dir() or (not dest.suffix and not dest.exists()):
            dest.mkdir(parents=True, exist_ok=True)
            dest = dest / f"{manifest.id}-{manifest.version}.axmod"
        else:
            dest.parent.mkdir(parents=True, exist_ok=True)

    excluded_names = {"__pycache__", ".pytest_cache", ".git", ".DS_Store"}

    with zipfile.ZipFile(dest, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for file in sorted(src_dir.rglob("*")):
            if not file.is_file():
                continue
            rel_parts = file.relative_to(src_dir).parts
            # Neither this archive nor the earlier ones ("mods pack ." writes in ./dist).
            if file.resolve() == dest.resolve() or rel_parts[0] == "dist" or file.suffix == ".axmod":
                continue
            if any(part in excluded_names for part in rel_parts):
                continue
            arcname = file.relative_to(src_dir).as_posix()
            zf.write(file, arcname=arcname)

    logger.info("Packed mod '%s' (v%s) into %s", manifest.id, manifest.version, dest)
    return dest
