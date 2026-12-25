"""axiom/kernel/store.py

Decentralized mod store client, catalog index fetcher, and cryptographically
verified mod package installer (Rules §1.2 & §6.12).
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
import hashlib
import json
import os
from pathlib import Path
import shutil
import tempfile
from typing import Any
import urllib.parse
import urllib.request
import zipfile

from axiom.kernel.settings import load_config, save_config
from axiom.kernel.dependencies import check_mod_python_dependencies
from axiom.kernel.manifest import (
    _MOD_ID_REGEX,
    ManifestError,
    ModManifest,
    load_manifest,
    load_manifest_from_archive,
)
from axiom.logger import logger


class StoreError(Exception):
    """Raised on store query, fetch, or resolution errors."""


class ModIntegrityError(StoreError):
    """Raised when a downloaded mod archive fails SHA-256 cryptographic verification (Rule §6.12)."""


@dataclass
class StoreModEntry:
    """Descriptor of a mod available in a store index."""

    id: str
    version: str
    axiom_api: int
    name: str
    description: str
    author: str
    download_url: str
    sha256: str
    dependencies: dict[str, str] = field(default_factory=dict)
    python_requires: list[str] = field(default_factory=list)
    provides: list[str] = field(default_factory=list)
    raw_data: dict[str, Any] = field(default_factory=dict)


def calculate_sha256(file_path: Path | str) -> str:
    """Compute the hexadecimal SHA-256 digest of a file in streaming chunks."""
    path = Path(file_path)
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(65536):
            h.update(chunk)
    return h.hexdigest()


def _version_sort_key(version_str: str) -> tuple[Any, ...]:
    """Comparable sort key for SemVer strings (falls back to numeric tuples)."""
    try:
        from packaging.version import Version
        return (1, Version(version_str))
    except Exception:
        parts: list[int] = []
        for token in str(version_str).lstrip("vV").split("."):
            digits = ""
            for ch in token:
                if ch.isdigit():
                    digits += ch
                else:
                    break
            parts.append(int(digits) if digits else 0)
        return (0, tuple(parts), str(version_str))


def safe_extract_zip(archive_path: Path | str, dest_dir: Path | str) -> Path:
    """Safely extract a .axmod/.zip archive into ``dest_dir``, rejecting Zip Slip.

    Refuses absolute paths, Windows drive letters, ``..`` traversal, symlinks,
    and any member whose resolved path escapes ``dest_dir``.
    If the archive wraps all files in a single top-level directory containing
    ``mod.toml``, returns that inner directory; otherwise returns ``dest_dir``.
    """
    dest = Path(dest_dir).resolve()
    dest.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(archive_path, "r") as zf:
        for info in zf.infolist():
            member = info.filename
            norm = member.replace("\\", "/")
            if (
                "\x00" in norm
                or norm.startswith("/")
                or (len(norm) >= 2 and norm[1] == ":")
            ):
                raise StoreError(f"Unsafe path in archive '{archive_path}': {member!r}")
            parts = Path(norm).parts
            if any(part == ".." for part in parts):
                raise StoreError(
                    f"Path traversal ('..') detected in archive '{archive_path}': {member!r}"
                )
            unix_mode = (info.external_attr >> 16) & 0o170000
            if unix_mode == 0o120000:
                raise StoreError(f"Symlink entry refused in archive '{archive_path}': {member!r}")
            target = (dest / norm).resolve()
            try:
                target.relative_to(dest)
            except ValueError as err:
                raise StoreError(
                    f"Archive member '{member}' escapes destination directory."
                ) from err
            if target == dest and not norm.endswith("/"):
                raise StoreError(f"Unsafe archive member pointing to destination root: {member!r}")
        # Extract using normalized POSIX separators so Windows-packed archives with `\`
        # do not create literal backslash filenames on POSIX.
        for info in zf.infolist():
            norm = info.filename.replace("\\", "/")
            if not norm or norm.endswith("/"):
                continue
            target = (dest / norm).resolve()
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(zf.read(info.filename))

    # Normalize case-variant MOD.TOML -> mod.toml for case-sensitive filesystems,
    # and pick the shallowest directory containing mod.toml.
    manifests = sorted(
        (p for p in dest.rglob("*") if p.is_file() and p.name.lower() == "mod.toml"),
        key=lambda p: (len(p.relative_to(dest).parts), p.as_posix()),
    )
    if manifests:
        top_manifest = manifests[0]
        if top_manifest.name != "mod.toml":
            canonical = top_manifest.with_name("mod.toml")
            if not canonical.exists():
                top_manifest.rename(canonical)
            top_manifest = canonical
        return top_manifest.parent
    return dest


_STORE_CACHE_TTL_SECONDS = 900.0  # 15 minutes


def get_default_store_cache_path() -> Path:
    """Return cache file location for remote store index (respecting AXIOM_DATA_DIR/paths)."""
    env_cache = os.environ.get("AXIOM_STORE_CACHE_PATH")
    if env_cache:
        return Path(env_cache).resolve()
    from axiom import paths as axiom_paths
    if os.environ.get("AXIOM_DATA_DIR") or axiom_paths._data_root_override is not None:
        return (axiom_paths._data_root() / "store_cache.json").resolve()
    return (axiom_paths.get_app_cache_dir() / "store_cache.json").resolve()


def fetch_store_index(
    repo_url: str | Path | None = None,
    cache_path: Path | str | None = None,
    refresh: bool = False,
) -> list[StoreModEntry]:
    """Fetch and parse store catalog index from remote URL or local path.

    Supports local file paths, file:// URIs, and http(s):// URLs.
    Caches results locally unless refresh=True.
    """
    import time as _time
    cache_file = Path(cache_path).resolve() if cache_path else get_default_store_cache_path()

    # Use local cache only when fresh (within TTL) and not explicitly refreshing
    if not refresh and repo_url is None and cache_file.is_file():
        try:
            age = _time.time() - cache_file.stat().st_mtime
            if age <= _STORE_CACHE_TTL_SECONDS:
                cached_data = json.loads(cache_file.read_text(encoding="utf-8"))
                return _parse_index_json(cached_data)
        except Exception as err:
            logger.debug("Failed to read store cache from %s: %s", cache_file, err)

    is_empty_fallback = False
    if repo_url is None:
        # Default fallback to repo-bundled index if present, else empty
        from axiom.kernel.loader import get_official_mods_dir
        local_dist_index = get_official_mods_dir().parent / "dist" / "mods" / "store_index.json"
        if local_dist_index.is_file():
            raw_json = local_dist_index.read_text(encoding="utf-8")
        else:
            raw_json = json.dumps({"version": 1, "repository_name": "Local Store", "mods": []})
            is_empty_fallback = True
    else:
        from axiom.kernel.stores import open_store
        entries = open_store(repo_url).mods
        raw_json = json.dumps({"mods": [e.raw_data | {"download_url": e.download_url} for e in entries]})

    data = json.loads(raw_json)
    entries = _parse_index_json(data)

    # Update default cache only for real indexes (never permanently cache empty fallback
    # and never let custom --repo queries poison the default cache).
    if (repo_url is None and not is_empty_fallback) or cache_path is not None:
        try:
            cache_file.parent.mkdir(parents=True, exist_ok=True)
            cache_file.write_text(raw_json, encoding="utf-8")
        except Exception as err:
            logger.debug("Failed to update store cache at %s: %s", cache_file, err)

    return entries


def _as(kind: type, value: Any) -> Any:
    """A list written by somebody else: a value of another type counts as absent."""
    return value if isinstance(value, kind) else kind()


def _parse_index_json(data: dict[str, Any]) -> list[StoreModEntry]:
    """Parse raw dictionary into StoreModEntry list."""
    mods_list = data.get("mods") if isinstance(data, dict) else None
    entries: list[StoreModEntry] = []
    for item in mods_list if isinstance(mods_list, list) else []:
        if not isinstance(item, dict):
            continue
        mod_id = item.get("id")
        if not isinstance(mod_id, str) or not _MOD_ID_REGEX.match(mod_id):
            continue
        entries.append(
            StoreModEntry(
                id=mod_id,
                version=str(item.get("version", "0.1.0")),
                axiom_api=item["axiom_api"] if isinstance(item.get("axiom_api", 1), int) and "axiom_api" in item else 1,
                name=str(item.get("name", mod_id)),
                description=str(item.get("description", "")),
                author=str(item.get("author", "")),
                download_url=str(item.get("download_url", "")),
                sha256=str(item.get("sha256", "")).lower().strip(),
                dependencies=_as(dict, item.get("dependencies")),
                python_requires=_as(list, item.get("python_requires")),
                provides=[str(p) for p in _as(list, item.get("provides"))],
                raw_data=item,
            )
        )
    return entries


def search_store(
    query: str,
    entries: list[StoreModEntry] | None = None,
    repo_url: str | Path | None = None,
) -> list[StoreModEntry]:
    """Search available mods matching query keywords."""
    if entries is None:
        entries = fetch_store_index(repo_url=repo_url)

    q = query.lower().strip()
    if not q:
        return list(entries)

    results: list[StoreModEntry] = []
    for e in entries:
        if (
            q in e.id.lower()
            or q in e.name.lower()
            or q in e.description.lower()
            or q in e.author.lower()
            or any(q in p.lower() for p in e.provides)
        ):
            results.append(e)
    return results


_MAX_MOD = 200_000_000  # bytes


def _download_file(url: str, dest_path: Path, *, allow_local: bool = True) -> Path:
    """Download or copy a file from URL/file path to dest_path."""
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme in ("http", "https"):
        req = urllib.request.Request(url, headers={"User-Agent": "AxiomAI-Engine/1.0.0"})
        with urllib.request.urlopen(req, timeout=30) as resp, open(dest_path, "wb") as out:
            if parsed.scheme == "https" and not resp.geturl().startswith("https:"):
                raise StoreError(f"{url} leads to an address that is not protected (http).")
            size = 0
            while chunk := resp.read(65536):
                size += len(chunk)
                if size > _MAX_MOD:
                    raise StoreError(f"This mod is too big (more than {_MAX_MOD // 1_000_000} MB): {url}")
                out.write(chunk)
    elif parsed.scheme == "file":
        if not allow_local:
            raise StoreError(f"Remote store index cannot reference local file URL: {url!r}")
        src_path = Path(urllib.request.url2pathname(parsed.path))
        shutil.copy2(src_path, dest_path)
    else:
        if not allow_local:
            raise StoreError(f"Remote store index cannot reference local path: {url!r}")
        src_path = Path(url).resolve()
        if not src_path.is_file():
            raise FileNotFoundError(f"File not found: {src_path}")
        shutil.copy2(src_path, dest_path)
    return dest_path


def install_mod_from_store(
    mod_id: str,
    version: str | None = None,
    dest_dir: Path | str | None = None,
    repo_url: str | Path | None = None,
    enable: bool = True,
) -> Path:
    """Download, verify SHA-256, and install a mod from the store.

    Args:
        mod_id: Namespaced mod ID.
        version: Optional exact version string.
        dest_dir: Destination folder (default: the user mods folder, never the repository).
        repo_url: Optional index URL or file path.
        enable: Whether to enable the mod in the configuration.

    Returns:
        Path of the installed mod directory.

    Raises:
        StoreError: If mod is not found in store index.
        ModIntegrityError: If downloaded file SHA-256 does not match store metadata.
    """
    from axiom.kernel.stores import ModStore

    store = ModStore(str(repo_url or ""), "", mods=fetch_store_index(repo_url=repo_url))
    with downloaded(mod_id, store, version) as (manifest, archive):
        return _put_in_place(archive, manifest, dest_dir, enable)


@contextmanager
def downloaded(mod_id: str, store: Any, version: str | None = None) -> Iterator[tuple[ModManifest, Path]]:
    """A mod of a store, downloaded into a temporary folder and verified: (manifest, archive)."""
    candidates = [e for e in store.mods if e.id == mod_id]
    if not candidates:
        raise StoreError(f"Mod '{mod_id}' was not found in the store repository.")

    if version:
        matched = [e for e in candidates if e.version == version]
        if not matched:
            raise StoreError(f"Version '{version}' for mod '{mod_id}' not found.")
        target_entry = matched[0]
    else:
        # Pick highest SemVer version compatible with KERNEL_API (falling back to all
        # candidates so incompatible-API error surfaces cleanly if none match).
        from axiom.kernel.api import KERNEL_API
        compatible = [e for e in candidates if e.axiom_api == KERNEL_API]
        pool = compatible or candidates
        target_entry = max(pool, key=lambda e: _version_sort_key(e.version))

    index_is_remote = urllib.parse.urlparse(store.address).scheme in ("http", "https")

    with tempfile.TemporaryDirectory() as tmp_d:
        temp_axmod = Path(tmp_d) / f"{target_entry.id}.axmod"
        _download_file(target_entry.download_url, temp_axmod, allow_local=not index_is_remote)

        # 1. Cryptographic SHA-256 verification (Rule §6.12)
        actual_sha256 = calculate_sha256(temp_axmod)
        expected_sha256 = target_entry.sha256.lower().strip()
        if actual_sha256.lower() != expected_sha256:
            raise ModIntegrityError(
                f"Cryptographic integrity verification failed for mod '{mod_id}'!\n"
                f"  Expected SHA-256: {expected_sha256}\n"
                f"  Computed SHA-256: {actual_sha256}\n"
                f"The archive may have been altered or corrupted during download."
            )

        # 2. Manifest, version, and API check
        manifest = load_manifest_from_archive(temp_axmod)
        if manifest.id != target_entry.id:
            raise StoreError(
                f"Store entry '{target_entry.id}' contains a mod whose manifest id is '{manifest.id}'; refused."
            )
        if target_entry.version and manifest.version != target_entry.version:
            raise StoreError(
                f"Store entry '{target_entry.id}' advertised version '{target_entry.version}', "
                f"but archive manifest declares '{manifest.version}'; refused."
            )
        from axiom.kernel.api import KERNEL_API
        if manifest.axiom_api != KERNEL_API:
            raise StoreError(
                f"Mod '{mod_id}' requires incompatible axiom_api version: {manifest.axiom_api}"
            )

        # 3. Check python dependencies (Decision D-7)
        missing_py = check_mod_python_dependencies(manifest)
        if missing_py:
            for w in missing_py:
                logger.warning("[PythonDeps] %s", w)

        yield manifest, temp_axmod


def _set_aside_other_copies(mod_id: str, root: Path, keep: Path) -> None:
    """A copy placed by hand under another name would be loaded instead of the new
    one: it is renamed (hidden from the mod list), never deleted."""
    from axiom.kernel.loader import discover_mods
    for other, path in discover_mods([root]):
        if other.id == mod_id and path.parent == root and path != keep:
            aside = path.with_name(f".{path.name}.replaced")
            n = 1
            while aside.exists():
                n += 1
                aside = path.with_name(f".{path.name}.replaced{n}")
            path.rename(aside)
            logger.info("Previous copy of '%s' set aside: %s", mod_id, aside)


def _put_in_place(archive: Path, manifest: Any, dest_dir: Path | str | None, enable: bool) -> Path:
    """Unpack a verified archive (Zip Slip protection), replace the installed mod by it, enable it."""
    import threading

    with tempfile.TemporaryDirectory() as tmp_d:
        extracted_root = safe_extract_zip(archive, Path(tmp_d) / "extract")

        if dest_dir is None:
            from axiom.kernel.loader import get_user_mods_dir
            dest_dir = get_user_mods_dir()
        dest_root = Path(dest_dir).resolve()
        dest_root.mkdir(parents=True, exist_ok=True)
        target_dir = dest_root / manifest.id

        # True atomic sibling swap with backup & rollback on failure (H8).
        sibling_stage = Path(tempfile.mkdtemp(prefix=f".{manifest.id}.stage.", dir=dest_root))
        backup_dir = dest_root / f".{manifest.id}.backup.{os.getpid()}-{threading.get_ident()}"
        had_existing = target_dir.exists()
        moved_to_backup = False
        try:
            staged_mod = sibling_stage / "mod"
            shutil.copytree(extracted_root, staged_mod)
            if backup_dir.exists():
                shutil.rmtree(backup_dir, ignore_errors=True)
            if had_existing:
                target_dir.rename(backup_dir)
                moved_to_backup = True
            staged_mod.rename(target_dir)
            if moved_to_backup and backup_dir.exists():
                shutil.rmtree(backup_dir, ignore_errors=True)
        except BaseException:
            if moved_to_backup and backup_dir.exists() and not target_dir.exists():
                try:
                    backup_dir.rename(target_dir)
                except OSError:
                    pass
            raise
        finally:
            shutil.rmtree(sibling_stage, ignore_errors=True)

        _set_aside_other_copies(manifest.id, dest_root, target_dir)

    if enable:
        from axiom.kernel.loader import set_mod_enabled
        cfg = load_config()
        set_mod_enabled(cfg, manifest.id, True)
        save_config(cfg)

    logger.info("Successfully installed mod '%s' (v%s) to %s", manifest.id, manifest.version, target_dir)
    return target_dir


def install_mod_from_file(path: Path | str, enable: bool = True, check: Any = None) -> Any:
    """Install a mod received as a file (.axmod, .zip) or a folder. Nothing of it is run.
    ``check(folder)`` gives the errors of its content. Returns its manifest. Raises StoreError when it cannot work."""
    from axiom.kernel.archive import pack_mod
    from axiom.kernel.loader import get_official_mods_dir
    from axiom.kernel.tester import validate_mod_static

    source = Path(path).expanduser()
    if not source.exists():
        raise StoreError(f"No such file: {source}")
    with tempfile.TemporaryDirectory() as tmp_d:
        try:
            archive = Path(pack_mod(source, Path(tmp_d) / "mod.axmod")) if source.is_dir() else source
            root = safe_extract_zip(archive, Path(tmp_d) / "check")
        except StoreError:
            raise
        except Exception as err:
            raise StoreError(f"This file is not a mod: {err}") from err
        static = validate_mod_static(root)
        errors = static.errors + (check(root) if check and static.manifest else [])
        if static.manifest is None or errors:
            raise StoreError("This mod cannot work:\n" + "\n".join(f"  - {e}" for e in errors))
        manifest = static.manifest
        if (get_official_mods_dir() / manifest.id).is_dir():
            raise StoreError(f"'{manifest.id}' is a mod shipped with Axiom: it cannot be replaced by a file.")
        _put_in_place(archive, manifest, None, enable)
    return manifest


def install_and_start(path: Path | str, check: Any = None) -> tuple[Any, str, str]:
    """For an interface: install the file, start the mod in this process if it can be.
    Returns (manifest, outcome, reason) with outcome "now", "next_launch" or "failed"."""
    manifest = install_mod_from_file(path, check=check)
    return manifest, *start_installed(manifest.id)


def start_installed(mod_id: str) -> tuple[str, str]:
    """Start a mod that was just installed: (outcome, reason), as in `install_and_start`."""
    from axiom.kernel.loader import enable_mod_hot, get_mod_status, is_mod_active

    if is_mod_active(mod_id):  # its previous version is running
        return "next_launch", ""
    outcome = enable_mod_hot(mod_id, config=load_config())
    if outcome == "failed":
        return "failed", getattr(get_mod_status(mod_id), "reason", "") or outcome
    return "now" if outcome == "now" else "next_launch", ""


def is_removable(path: Path | str) -> bool:
    """True for a mod that the player installed, False for one shipped with Axiom."""
    from axiom.kernel.loader import get_user_mods_dir
    return Path(path).resolve().parent == get_user_mods_dir().resolve()


def uninstall_mod(mod_id: str) -> Path:
    """Take a mod of the player out of the mods folder. It is set aside under a hidden name,
    not deleted. Returns where it is. The games that used it keep what it had saved."""
    from axiom.kernel.loader import discover_mods, get_user_mods_dir, set_mod_enabled

    root = get_user_mods_dir().resolve()
    for manifest, path in discover_mods():
        if manifest.id == mod_id:
            break
    else:
        raise StoreError(f"No installed mod is called '{mod_id}'.")
    if path.resolve().parent != root:
        raise StoreError(f"'{mod_id}' is shipped with Axiom: it can be turned off, not removed.")
    aside, n = path.with_name(f".{path.name}.removed"), 1
    while aside.exists():
        n += 1
        aside = path.with_name(f".{path.name}.removed{n}")
    path.rename(aside)
    _set_aside_other_copies(mod_id, root, path)  # or the folder would come back in place of the archive
    cfg = load_config()
    set_mod_enabled(cfg, mod_id, False)
    save_config(cfg)
    return aside


def publish_mod_to_store_spec(
    mod_path: Path | str,
    download_url: str = "",
    output_json: Path | str | None = None,
) -> dict[str, Any]:
    """Inspect a mod directory or archive, calculate its SHA-256, and produce a store index entry.

    Args:
        mod_path: Path to mod folder or .axmod file.
        download_url: Public URL where the archive will be hosted.
        output_json: Optional path to save or append this specification.

    Returns:
        Dictionary conforming to StoreModEntry JSON format.
    """
    path = Path(mod_path).resolve()
    temp_dir = None
    try:
        if path.is_dir():
            from axiom.kernel.archive import pack_mod

            temp_dir = tempfile.TemporaryDirectory()
            archive_path = pack_mod(path, output_path=Path(temp_dir.name) / "package.axmod")
            manifest = load_manifest(path)
        elif path.is_file() and path.suffix in (".axmod", ".zip"):
            archive_path = path
            manifest = load_manifest_from_archive(path)
        else:
            raise ValueError(f"Invalid mod path: {path}")

        sha256_hash = calculate_sha256(archive_path)
    finally:
        if temp_dir:
            temp_dir.cleanup()

    entry = {
        "id": manifest.id,
        "version": manifest.version,
        "axiom_api": manifest.axiom_api,
        "name": manifest.name,
        "description": manifest.description,
        "author": manifest.author,
        "download_url": download_url or f"{manifest.id}-{manifest.version}.axmod",
        "sha256": sha256_hash,
        "dependencies": {k: v.version_spec for k, v in manifest.dependencies.items()},
        "python_requires": manifest.python_requires,
        "provides": manifest.ordering.provides,
    }

    if output_json:
        out_p = Path(output_json).resolve()
        out_p.parent.mkdir(parents=True, exist_ok=True)
        if out_p.is_file():
            try:
                data = json.loads(out_p.read_text(encoding="utf-8"))
            except Exception:
                data = {"version": 1, "repository_name": "Axiom Mod Repository", "mods": []}
        else:
            data = {"version": 1, "repository_name": "Axiom Mod Repository", "mods": []}

        # Replace existing or append
        existing_index = next((i for i, m in enumerate(data.get("mods", [])) if m.get("id") == manifest.id and m.get("version") == manifest.version), None)
        if existing_index is not None:
            data["mods"][existing_index] = entry
        else:
            data.setdefault("mods", []).append(entry)

        out_p.write_text(json.dumps(data, indent=2), encoding="utf-8")

    return entry
