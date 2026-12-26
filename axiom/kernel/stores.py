"""axiom/kernel/stores.py

Mod stores: anybody can open one, Axiom only has to be given its address.

A store is a folder reachable on the web (or on this computer) that holds a file named
`axiom-store.json`, the list of its mods, and usually the mods themselves (`.axmod`):

    https://example.org/mods/axiom-store.json
    https://example.org/mods/me.bitter_cold-1.0.0.axmod

The list is written by `build_store` (`axiom mods store build FOLDER`). Its format:

    {"axiom_store": 1, "name": "...", "description": "...",
     "mods": [{"id": "me.bitter_cold", "version": "1.0.0", "axiom_api": 1, "name": "...",
               "description": "...", "author": "...", "sha256": "...",
               "download_url": "me.bitter_cold-1.0.0.axmod",      # relative to the list, or a whole address
               "locales": {"fr": {"title": "...", "description": "..."}}}]}
"""

from __future__ import annotations

from dataclasses import dataclass, field
from http.client import HTTPException
import json
from pathlib import Path
from typing import Any
import urllib.error
import urllib.parse
import urllib.request

from axiom.kernel.settings import load_config, save_config
from axiom.kernel.store import StoreError, StoreModEntry, _parse_index_json, _version_sort_key
from axiom.logger import logger

STORE_FILE = "axiom-store.json"
_MAX_LIST = 5_000_000  # bytes
_USER_AGENT = {"User-Agent": "AxiomAI-Engine"}


class NoStoreError(StoreError):
    """Nothing at this address is a store."""


@dataclass
class ModStore:
    """A store that was read. `address` is the one of its list."""

    address: str
    name: str
    description: str = ""
    mods: list[StoreModEntry] = field(default_factory=list)


def _is_web(address: str) -> bool:
    return urllib.parse.urlparse(address).scheme in ("http", "https")


def possible_addresses(address: str) -> list[str]:
    """Where the list may be, from what a person types: a site, a folder of it, a GitHub or GitLab
    project, the list itself. `https://` may be left out."""
    address = address.strip()
    if not address:
        raise NoStoreError("No address given.")
    local = Path(address).expanduser()
    if "://" not in address and local.exists():
        return [str((local / STORE_FILE if local.is_dir() else local).resolve())]
    if "://" not in address:
        address = "https://" + address
    try:
        url = urllib.parse.urlparse(address)
    except ValueError as err:
        raise NoStoreError(f"Not a web address: {address}") from err
    if url.scheme not in ("http", "https") or not url.hostname:
        raise NoStoreError(f"Not a web address: {address}")
    if url.path.lower().endswith(".json"):
        return [address]
    parts = [p for p in url.path.split("/") if p]
    if url.hostname in ("github.com", "www.github.com") and len(parts) >= 2:
        branch, inside = (parts[3], parts[4:]) if parts[2:3] == ["tree"] and len(parts) > 3 else ("HEAD", [])
        repo = parts[1].removesuffix(".git")
        return ["https://raw.githubusercontent.com/" + "/".join([parts[0], repo, branch, *inside, STORE_FILE])]
    if url.hostname == "gitlab.com" and len(parts) >= 2 and "-" not in parts:
        parts[-1] = parts[-1].removesuffix(".git")
        return ["https://gitlab.com/" + "/".join([*parts, "-", "raw", "HEAD", STORE_FILE])]
    base = f"{url.scheme}://{url.netloc}/"
    found = [base + "/".join([*parts, STORE_FILE])]
    if parts and "." in parts[-1]:  # a page of the site: its folder
        found.append(base + "/".join([*parts[:-1], STORE_FILE]))
    found.append(base + STORE_FILE)
    return list(dict.fromkeys(found))


def _read(address: str) -> tuple[str, str]:
    """The text at this address, and the address that answered."""
    if not _is_web(address):
        path = Path(address)
        if path.suffix.lower() != ".json" or not path.is_file():
            raise NoStoreError(f"No {STORE_FILE} here: {path.parent}")
        return path.read_text(encoding="utf-8"), str(path)
    with urllib.request.urlopen(urllib.request.Request(address, headers=_USER_AGENT), timeout=15) as answer:
        final = answer.geturl()
        if address.startswith("https:") and not final.startswith("https:"):
            raise StoreError(f"{address} leads to an address that is not protected (http).")
        body = answer.read(_MAX_LIST + 1)
    if len(body) > _MAX_LIST:
        raise StoreError(f"The list of {address} is too big.")
    return body.decode("utf-8-sig"), final


def _file_address(index: str, given: str) -> str:
    """The whole address of a mod, given as written in the list. "" when the list may not point there."""
    if not given:
        return ""
    if not _is_web(index):
        return given if "://" in given or Path(given).is_absolute() else str(Path(index).parent / urllib.parse.unquote(given))
    whole = urllib.parse.urljoin(index, given)
    there, here = urllib.parse.urlparse(whole), urllib.parse.urlparse(index)
    if there.scheme == "https" or (there.scheme == "http" == here.scheme and there.netloc == here.netloc):
        return whole
    return ""


def open_store(address: str | Path) -> ModStore:
    """Read a store from its address. Raises NoStoreError when there is none, StoreError when it cannot be read."""
    problem = ""
    for candidate in possible_addresses(str(address)):
        try:
            text, final = _read(candidate)
            data = json.loads(text)
        except urllib.error.HTTPError as err:
            if err.code not in (403, 404, 410):
                problem = f"{candidate}: {err}"
            continue
        except (UnicodeDecodeError, json.JSONDecodeError):
            continue  # a site that answers everything with a page
        except (OSError, ValueError, HTTPException) as err:
            raise StoreError(f"{urllib.parse.urlparse(candidate).netloc or candidate}: {getattr(err, 'reason', err)}") from err
        if not isinstance(data, dict) or not isinstance(data.get("mods"), list):
            continue
        store = ModStore(
            address=candidate,  # not where it leads to, which may change every day
            name=str(data.get("name") or data.get("repository_name") or "").strip()[:80]
            or urllib.parse.urlparse(final).netloc or Path(final).parent.name,
            description=str(data.get("description") or "").strip()[:500],
        )
        for entry in _parse_index_json(data):
            entry.download_url = _file_address(final, entry.download_url)
            if entry.download_url:
                store.mods.append(entry)
            else:
                logger.warning("Store %s: '%s' has no address that Axiom may use", final, entry.id)
        return store
    if problem:
        raise StoreError(problem)
    raise NoStoreError(f"No store at this address (no {STORE_FILE}): {address}")


def offered(store: ModStore, lang: str | None = None) -> list[dict[str, Any]]:
    """What a store shows: one line per mod, its best version, in the language of the player.
    `state`: "new", "installed", "update", "shipped" (comes with Axiom) or "incompatible"."""
    from axiom.kernel.api import KERNEL_API
    from axiom.kernel.loader import discover_mods, get_official_mods_dir
    from axiom.kernel.settings import current_language

    lang = lang or current_language()
    here = {manifest.id: (manifest.version, path) for manifest, path in discover_mods()}
    official = get_official_mods_dir().resolve()
    best: dict[str, StoreModEntry] = {}
    for entry in store.mods:
        other = best.get(entry.id)
        if other is None or (entry.axiom_api == KERNEL_API, _version_sort_key(entry.version)) > (
            other.axiom_api == KERNEL_API, _version_sort_key(other.version)
        ):
            best[entry.id] = entry
    lines = []
    for entry in best.values():
        version, path = here.get(entry.id, ("", None))
        if path is not None and Path(path).resolve().parent == official:
            state = "shipped"
        elif entry.axiom_api != KERNEL_API:
            state = "incompatible"
        elif path is None:
            state = "new"
        else:
            state = "update" if _version_sort_key(entry.version) > _version_sort_key(version) else "installed"
        texts = entry.raw_data.get("locales")
        texts = texts.get(lang) if isinstance(texts, dict) else None
        texts = texts if isinstance(texts, dict) else {}
        lines.append({
            "id": entry.id, "version": entry.version, "author": entry.author, "state": state,
            "name": str(texts.get("title") or entry.name), "description": str(texts.get("description") or entry.description),
            "dependencies": sorted(entry.dependencies),
        })
    return sorted(lines, key=lambda line: line["name"].lower())


# ---------------------------------------------------------------------------
# The stores that the player added
# ---------------------------------------------------------------------------

def added_stores() -> list[dict[str, str]]:
    """[{"address", "name"}], in the order they were added."""
    return [dict(s) for s in getattr(load_config(), "mod_stores", []) if isinstance(s, dict) and s.get("address")]


def add_store(address: str | Path) -> ModStore:
    """Read a store and keep its address. Adding it again only refreshes its name."""
    store = open_store(address)
    cfg = load_config()
    kept = [s for s in added_stores() if s["address"] != store.address]
    cfg.mod_stores = [*kept, {"address": store.address, "name": store.name}]
    save_config(cfg)
    return store


def remove_store(address: str) -> bool:
    """Forget a store. The mods that came from it stay."""
    cfg, stores = load_config(), added_stores()
    cfg.mod_stores = [s for s in stores if address not in (s["address"], s["name"])]
    if len(cfg.mod_stores) == len(stores):
        return False
    save_config(cfg)
    return True


def install_and_start_from_store(address: str, mod_id: str, check: Any = None) -> tuple[Any, str, str]:
    """For an interface: download, verify, install and start. Same answer as `install_and_start`."""
    from axiom.kernel.store import downloaded, install_and_start

    with downloaded(mod_id, open_store(address)) as (_manifest, archive):
        return install_and_start(archive, check)


# ---------------------------------------------------------------------------
# For whoever opens a store
# ---------------------------------------------------------------------------

def build_store(folder: str | Path, name: str = "", description: str = "") -> tuple[Path, list[str]]:
    """Write the list of the mods of a folder (`.axmod` files; a mod left as a folder is packed first).
    Returns the list and the ids it holds. Mods hosted elsewhere, added by hand, are kept."""
    from axiom.kernel.archive import pack_mod
    from axiom.kernel.manifest import load_manifest_from_archive, parse_manifest_file
    from axiom.kernel.store import publish_mod_to_store_spec

    folder = Path(folder).expanduser().resolve()
    if not folder.is_dir():
        raise StoreError(f"No such folder: {folder}")
    index = folder / STORE_FILE
    old: dict[str, Any] = {}
    if index.is_file():
        try:
            old = json.loads(index.read_text(encoding="utf-8"))
        except json.JSONDecodeError as err:
            raise StoreError(f"{index} cannot be read, correct it or delete it: {err}") from err
    for mod in sorted(folder.glob("*/mod.toml")):
        if not mod.parent.name.startswith("."):
            manifest = parse_manifest_file(mod)
            pack_mod(mod.parent, folder / f"{manifest.id}-{manifest.version}.axmod")
    entries = [e for e in old.get("mods", []) if isinstance(e, dict) and "://" in str(e.get("download_url", ""))]
    for archive in sorted(folder.rglob("*.axmod")):
        try:
            entry = publish_mod_to_store_spec(archive, urllib.parse.quote(archive.relative_to(folder).as_posix()))
        except Exception as err:
            raise StoreError(f"{archive.name} is not a mod: {err}") from err
        locales = {
            lang: {key: texts[key] for key in ("title", "description") if texts.get(key)}
            for lang, texts in sorted(load_manifest_from_archive(archive).locales.items()) if isinstance(texts, dict)
        }
        if any(locales.values()):
            entry["locales"] = {lang: texts for lang, texts in locales.items() if texts}
        entries.append(entry)
    data = {
        "axiom_store": 1,
        "name": name or old.get("name") or folder.name,
        "description": description or old.get("description") or "",
        "mods": entries,
    }
    index.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return index, [entry["id"] for entry in entries]
