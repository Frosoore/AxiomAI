"""mods/axiom.ui.web/server.py

HTTP server of the web interface, on the standard library only: it serves the pages
of `static/` and acts as a JSON API gateway to the headless axiom engine.
Started by the `web_ui` service (`main.py`), itself called by `main_web.py`.
"""

import os
import json
import re
import urllib.parse
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from pathlib import Path
from typing import Any
import threading
from datetime import datetime, timezone
import uuid

from axiom.config import load_config, save_config, AppConfig, get_default_verbosity
from axiom.db_helpers import (
    create_new_save,
    provision_blank_universe,
    load_rules_for_session,
    load_active_entities,
    get_max_turn_id,
    get_current_time,
)
from axiom.savestore import (
    create_save,
    list_saves,
    prepare_save_for_play,
    resolve_save_db,
    find_save_db,
)
from axiom.universe import Universe
from axiom.session import Session
from axiom.logger import logger
from axiom.schema import create_universe_db, get_connection
from axiom.paths import get_universes_dir, get_settings_file, get_config_dir
import core
from core.localization import get_translations_dict, tr
from axiom.saves import NotANumberError
from core.st_parser import import_st_card

# Active session reference
ACTIVE_SESSION = None
ACTIVE_SESSION_LOCK = threading.RLock()

# Cooperative cancel for the in-flight turn (mirrors LLMBackend.cancel_event).
# A separate request thread sets the event; the turn thread raises GenerationCancelled.
TURN_CANCEL = threading.Event()
TURN_BUSY = False
TURN_BUSY_LOCK = threading.Lock()

# Paths of the last canonize preview, kept server-side: /canonize/apply must
# never trust staged_dir/src_dir/universe_db sent by the client (apply mirrors
# a tree with orphan purge + rmtree → arbitrary file deletion otherwise).
LAST_CANONIZE_PREVIEW: dict = {}
LAST_CANONIZE_LOCK = threading.Lock()

# Pages of the interface, shipped with the mod
WEB_DIR = Path(__file__).resolve().parent / "static"
# The application this mod runs in (bundled universes, music), wherever the mod is installed
PROJECT_ROOT = Path(core.__file__).resolve().parent.parent
_DEFAULT_ASSETS_BASE_DIR = Path.home() / "AxiomAI" / "assets"
ASSETS_BASE_DIR = _DEFAULT_ASSETS_BASE_DIR
# Repo-bundled ambiance tracks (opt-in: the app ships with none), mirrors
# ui/ambiance_manager.py::_pick_random_file's `assets/audio/<tag>/` layout.
AUDIO_ASSETS_DIR = PROJECT_ROOT / "assets" / "audio"

_AUDIO_CONTENT_TYPES = {".mp3": "audio/mpeg", ".ogg": "audio/ogg", ".wav": "audio/wav"}
_IMAGE_CONTENT_TYPES = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".gif": "image/gif",
}
_MAX_JSON_BODY_BYTES = 20 * 1024 * 1024
# The page runs its own script and nothing else: a text of the AI that would slip through
# the escaping of app.js still could not run anything.
_PAGE_POLICY = (
    "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data: blob:; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
)


def _get_assets_base_dir() -> Path:
    """Resolve assets directory dynamically (honoring AXIOM_DATA_DIR & test monkeypatches)."""
    if ASSETS_BASE_DIR != _DEFAULT_ASSETS_BASE_DIR:
        return Path(ASSETS_BASE_DIR)
    from axiom import paths as axiom_paths
    return axiom_paths._data_root() / "assets"


def _is_confined_universe_path(
    raw_path: str | Path,
    *,
    allow_bundled: bool = False,
    allow_root_itself: bool = False,
) -> bool:
    """Return True iff `raw_path` resolves inside the AxiomAI universes library."""
    if not raw_path or not str(raw_path).strip():
        return False
    try:
        resolved = Path(raw_path).resolve()
    except OSError:
        return False
    from axiom import paths as axiom_paths
    roots = [axiom_paths.get_universes_dir().resolve()]
    if allow_bundled:
        bundled = (PROJECT_ROOT / "universes").resolve()
        if bundled not in roots:
            roots.append(bundled)
    for root in roots:
        if resolved.is_relative_to(root):
            if not allow_root_itself and resolved == root:
                return False
            return True
    return False


def _is_confined_save_db_path(raw_path: str | Path) -> bool:
    """Return True iff `raw_path` resolves inside saves/universes or matches ACTIVE_SESSION."""
    if not raw_path or not str(raw_path).strip():
        return False
    try:
        resolved = Path(raw_path).resolve()
    except OSError:
        return False
    from axiom import paths as axiom_paths
    roots = [
        axiom_paths.get_saves_dir().resolve(),
        axiom_paths.get_universes_dir().resolve(),
        (PROJECT_ROOT / "universes").resolve(),
    ]
    for root in roots:
        if resolved.is_relative_to(root):
            return True
    if ACTIVE_SESSION is not None:
        try:
            if resolved == Path(ACTIVE_SESSION._db_path).resolve():
                return True
        except OSError:
            pass
    return False


def _ensure_universe_db(uni_path: str | Path) -> Path:
    """Resolve a universe path (folder or .db), compiling fresh folder universes on demand."""
    p = Path(uni_path)
    if p.is_dir():
        cached = p / ".axiom-cache" / "universe.db"
        if not cached.exists() and (p / "universe.toml").is_file():
            from axiom.dev import ensure_compiled
            return ensure_compiled(p)
        return cached
    return p


def _categorize_mod_web(manifest) -> tuple[str, str]:
    """Headless category label & icon for a mod manifest (mirrors Qt ModsDialog)."""
    provides = manifest.ordering.provides
    mid = manifest.id.lower()
    if "world" in mid or "world_model" in provides:
        return (tr("category_world_model"), "🌍")
    if "turn" in mid or "turn_pipeline" in provides:
        return (tr("category_turn_pipeline"), "🔄")
    if "time" in mid or "time" in provides:
        return (tr("category_time"), "⏳")
    if "inventory" in mid or "inventory" in provides:
        return (tr("category_inventory"), "🎒")
    if "rag" in mid or "living_memory" in mid or "memory" in mid:
        return (tr("category_memory"), "🧠")
    if "providers" in mid or "driver" in mid or "llm" in mid:
        return (tr("category_providers"), "🤖")
    if "illustrations" in mid or "images" in mid or "art" in mid:
        return (tr("category_illustrations"), "🎨")
    if "ui" in mid or "cli" in mid:
        return (tr("category_ui"), "🖥️")
    if "stat_dynamics" in mid or "dynamics" in mid or "stats" in provides:
        return (tr("category_mechanics"), "⚙️")
    if manifest.contributes.patches:
        return (tr("category_patches"), "⚡")
    if "data" in provides or "storage" in provides:
        return (tr("category_data"), "📦")
    return (tr("category_extension"), "🧩")


def _build_mods_overview(cfg: AppConfig | None = None) -> dict:
    """Build complete runtime & planning overview of installed mods for Web Mod Manager."""
    from axiom.kernel.store import is_removable
    from axiom.cli.mods_cmd import discover_installed_mods
    from axiom.mod_groups import mod_group
    from axiom.kernel.loader import (
        STATE_ACTIVE,
        STATE_DISABLED,
        STATE_ENABLED,
        STATE_NEXT_LAUNCH,
        get_kernel_registry,
        get_load_state,
        get_mod_status,
        get_user_mod_order,
        is_enabled_by_default,
        is_mod_active,
        is_mod_enabled,
        is_mod_enabled_in_config,
        is_mod_usable,
        is_safe_mode,
        plan_modpack,
    )

    if cfg is None:
        cfg = load_config()

    installed = discover_installed_mods()
    user_order = get_user_mod_order(cfg)
    rank = {mid: i for i, mid in enumerate(user_order)}
    fallback = len(rank)
    ordered = sorted(installed, key=lambda pair: (rank.get(pair[0].id, fallback), pair[0].id))

    plan = plan_modpack(installed=ordered, config=cfg)
    load_state = get_load_state()
    creator = get_kernel_registry().get_service("mod_creator")
    excl_conflicts = [
        {"slot": slot_name, "winner": contenders[0], "contenders": list(contenders)}
        for slot_name, contenders in plan.exclusive_conflicts
    ]

    mods_out = []
    for idx, (manifest, m_path) in enumerate(ordered, start=1):
        mid = manifest.id
        enabled = is_mod_enabled_in_config(mid, cfg, manifest) if is_safe_mode() else is_mod_enabled(mid, cfg, manifest)
        active = is_mod_active(mid)
        usable = is_mod_usable(mid, cfg)
        current = get_mod_status(mid)
        planned = plan.statuses.get(mid)

        if current is not None and current.state == STATE_NEXT_LAUNCH:
            ui_state, reason = "next_launch_off", current.reason
        elif active or (current is not None and current.state == STATE_ACTIVE):
            ui_state, reason = "active", (current.reason if current else "")
        elif not enabled:
            ui_state, reason = "disabled", (planned.reason if planned else "")
        elif current is not None and current.state not in (STATE_DISABLED, STATE_ENABLED, STATE_ACTIVE):
            ui_state, reason = "not_loaded", current.reason
        elif planned is not None and planned.state != STATE_ENABLED:
            ui_state, reason = "not_loaded", planned.reason
        else:
            ui_state, reason = "next_launch_on", ""

        cat_label, cat_icon = _categorize_mod_web(manifest)
        mod_conflicts = []
        for c in excl_conflicts:
            if mid in c["contenders"]:
                if c["winner"] == mid:
                    mod_conflicts.append({
                        "slot": c["slot"],
                        "role": "winner",
                        "winner": c["winner"],
                        "others": [m for m in c["contenders"] if m != mid],
                    })
                else:
                    mod_conflicts.append({
                        "slot": c["slot"],
                        "role": "overridden",
                        "winner": c["winner"],
                        "others": [m for m in c["contenders"] if m != mid],
                    })

        dependents = load_state.dependents_of(mid) if load_state is not None else []
        mods_out.append({
            "id": mid,
            "version": manifest.version,
            "name": manifest.localized_name(),
            "description": manifest.localized_description(),
            "author": manifest.author or "",
            "enabled": enabled,
            "enabled_by_default": is_enabled_by_default(manifest),
            "active": active,
            "usable": usable,
            "status": ui_state,
            "runtime_state": current.state if current is not None else (planned.state if planned else STATE_DISABLED),
            "reason": reason,
            "priority": idx,
            "path": str(m_path),
            "removable": is_removable(m_path),
            "changeable": creator is not None and creator.can_change(mid, m_path),
            "is_archive": bool(m_path.is_file() and m_path.suffix == ".axmod"),
            "axiom_api": manifest.axiom_api,
            "group": mod_group(manifest, m_path),
            "category": cat_label,
            "category_icon": cat_icon,
            "provides": list(manifest.ordering.provides),
            "hooks": list(manifest.contributes.hooks),
            "slots": list(manifest.contributes.slots),
            "patches": list(manifest.contributes.patches),
            "provides_slots": list(manifest.provides_slots.keys()),
            "dependencies": {k: str(v) for k, v in manifest.dependencies.items()},
            "python_requires": list(manifest.python_requires),
            "dependents": list(dependents),
            "conflicts": mod_conflicts,
        })

    from axiom.kernel.loader import unreadable_mods
    from axiom.paths import get_settings_file
    return {
        "safe_mode": is_safe_mode(),
        # First launch: the page asks which mods to use (DOC §4.4).
        "first_choice": not get_settings_file().exists() and not is_safe_mode(),
        "user_order": list(user_order),
        "exclusive_conflicts": excl_conflicts,
        "unreadable": [{"folder": folder, "reason": reason} for folder, reason in unreadable_mods()],
        "mods": mods_out,
    }


def pick_ambiance_track(tag: str) -> str | None:
    """Pick a random ambiance track for `tag`, or None if none are bundled.

    Mirrors ui/ambiance_manager.py::_pick_random_file. `AUDIO_ASSETS_DIR` is a
    module attribute (not a call-time constant) so tests can monkeypatch it
    without writing into the real repo's assets/ folder.
    """
    import random
    safe_tag = "".join(c for c in tag if c.isalnum() or c in "_-")
    audio_dir = AUDIO_ASSETS_DIR / safe_tag
    if not audio_dir.is_dir():
        return None
    files = [f.name for f in audio_dir.iterdir() if f.is_file() and f.suffix.lower() in _AUDIO_CONTENT_TYPES]
    return random.choice(files) if files else None

def _read_store(address: str) -> tuple[Any, str]:
    """(store, "") or (None, what to tell the player)."""
    from axiom.kernel import stores
    from core.localization import tr
    try:
        return stores.open_store(address), ""
    except stores.NoStoreError:
        return None, tr("stores_not_here")
    except stores.StoreError as err:
        return None, tr("stores_unreachable", reason=str(err))


def _validate_store_repo_url(repo: str | None) -> tuple[bool, str]:
    """Allow None/empty, http(s) URLs, or existing local .json index files (reject file:// or non-JSON)."""
    if not repo:
        return True, ""
    s = str(repo).strip()
    if s.lower().startswith(("http://", "https://")):
        return True, ""
    if s.lower().startswith("file://") or "://" in s:
        return False, "Unsupported store repo URI scheme"
    p = Path(s).resolve()
    if not p.is_file() or p.suffix.lower() != ".json":
        return False, "Local store repo must be an existing .json index file"
    return True, ""


def _populate_preview_path(uni_path: str) -> Path:
    """Where the proposal of the AI waits for "Apply": outside the universe, which would
    otherwise take it for its own database. Any other edit of the universe discards it."""
    import hashlib
    from axiom import paths
    name = hashlib.sha256(str(Path(uni_path).resolve()).encode("utf-8")).hexdigest()[:16]
    return paths.get_app_cache_dir() / "populate_preview" / f"{name}.db"


def _definition_diff(before_db: "str | Path", after_db: "str | Path") -> str:
    """What the proposal adds and changes, as text."""
    import tempfile
    from axiom.decompile import decompile_universe
    from axiom.library import diff_source_trees
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        trees = [Path(tmp) / "before", Path(tmp) / "after"]
        for db, tree in zip((before_db, after_db), trees):
            decompile_universe(db, tree)
        return "\n".join(d["diff"] for d in diff_source_trees(*trees))


def _copy_db(source: Path, target: Path) -> None:
    """Copy a database with its last writes (a plain file copy misses the `-wal`)."""
    import sqlite3
    from contextlib import closing
    with closing(sqlite3.connect(str(source))) as src, closing(sqlite3.connect(str(target))) as dst:
        src.backup(dst)


def _generated_mod_json(result: Any) -> dict:
    """What the page shows of a mod just written by the AI."""
    return {
        "status": "success",
        "mod_id": result.mod_id,
        "staged_dir": str(result.staged_dir),
        "tests_passed": result.tests_passed,
        "has_code": result.has_code,
        "file_diffs": result.file_diffs,
        "error_report": result.error_report,
        "manifest": {
            "id": result.manifest.id,
            "version": result.manifest.version,
            "name": result.manifest.name,
            "description": result.manifest.description,
            "author": result.manifest.author,
        },
    }


def _staged_dir_or_error(handler: Any, creator: Any, payload: dict) -> Path | None:
    """The preparation folder named by the page, only if it is one of the creator's."""
    staged_dir = str(payload.get("staged_dir") or "").strip()
    root = creator.get_default_staged_mods_dir().resolve()
    staged = Path(staged_dir).resolve()
    if not staged_dir or not staged.is_dir() or staged == root or not staged.is_relative_to(root):
        handler.send_error_json(403, "staged_dir must be an existing staged mod directory")
        return None
    return staged


def _mod_creator_or_error(handler):
    """The mod creator service, or None (error already sent) without its mod."""
    from axiom.kernel.loader import get_kernel_registry

    creator = get_kernel_registry().get_service("mod_creator")
    if creator is None:
        handler.send_error_json(503, "Enable the mod 'axiom.mod_creator' to create mods.")
    return creator


class AxiomWebHandler(BaseHTTPRequestHandler):
    
    def log_message(self, format, *args):
        # Override to suppress spam in terminal logs
        pass

    # Ports/hosts the local web UI may legitimately be reached on. TICKET-094:
    # the front is served by this same process (same-origin `fetch('/api/...')`
    # calls), so it needs no CORS grant -- Access-Control-Allow-Origin was
    # previously "*", which let ANY page open in the same browser read/mutate
    # this local API (saves, memory, hardcore-delete...) regardless of origin.
    _MUTATING_METHODS = ("POST", "PUT", "DELETE", "PATCH")
    # These POST routes take no meaningful JSON body (front calls them as
    # `fetch(url, {method: 'POST'})` with no Content-Type/body at all), so the
    # JSON Content-Type gate below would reject legitimate same-origin calls.
    _JSON_CT_EXEMPT_PATHS = (
        "/api/settings/test-connection",
        "/api/creator/populate/apply",
    )

    def send_cors_headers(self):
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")

    def _security_guard(self) -> bool:
        """Anti DNS-rebinding / anti-CSRF gate, run before any route logic.

        1. `Host` must name this server (127.0.0.1/localhost/[::1] + the real
           bound port) -- rejects DNS-rebinding attacks that point an
           attacker-controlled hostname at 127.0.0.1.
        2. For mutating methods, an `Origin` (or, failing that, `Referer`)
           header that names a *different* origin is rejected. Absent both
           headers, the request is allowed through (curl, the test suite, and
           other non-browser clients don't send them; a same-origin browser
           fetch always does).
        3. For mutating `/api/...` requests that are not multipart uploads,
           the body must be declared `application/json` -- a third-party page
           cannot set that header on a cross-origin `fetch`/form submission
           without triggering a CORS preflight, which this server (having no
           Access-Control-Allow-Origin) will not satisfy.
        Sends a 403 JSON error and returns False on rejection.
        """
        port = self.server.server_port
        allowed_hosts = {f"127.0.0.1:{port}", f"localhost:{port}", f"[::1]:{port}"}
        host = self.headers.get("Host", "")
        if host not in allowed_hosts:
            self.send_error_json(403, "Invalid Host header")
            return False

        if self.command not in self._MUTATING_METHODS:
            # Some reads cost something (diagnostic, questions to the AI): a page of
            # another site must not trigger them with an <img>.
            fetch_site = self.headers.get("Sec-Fetch-Site", "")
            if fetch_site in ("cross-site", "same-site") and urllib.parse.urlparse(self.path).path.startswith("/api/"):
                self.send_error_json(403, "Cross-site request refused")
                return False
            return self._same_game_guard()

        allowed_origins = {
            f"http://127.0.0.1:{port}", f"http://localhost:{port}", f"http://[::1]:{port}",
        }
        origin = self.headers.get("Origin")
        referer = self.headers.get("Referer")
        if origin:
            if origin not in allowed_origins:
                self.send_error_json(403, "Origin not allowed")
                return False
        elif referer:
            try:
                parts = urllib.parse.urlsplit(referer)
                referer_origin = f"{parts.scheme}://{parts.netloc}"
            except Exception:
                referer_origin = ""
            if referer_origin not in allowed_origins:
                self.send_error_json(403, "Referer not allowed")
                return False
        # else: neither header present -> non-browser client, allow through.

        path = urllib.parse.urlparse(self.path).path
        if path.startswith("/api/") and path not in self._JSON_CT_EXEMPT_PATHS:
            ctype_base = self.headers.get("Content-Type", "").split(";")[0].strip().lower()
            if ctype_base not in ("application/json", "multipart/form-data"):
                self.send_error_json(403, "Content-Type must be application/json")
                return False

        return self._same_game_guard()

    def _same_game_guard(self) -> bool:
        """409 when the page shows another game than the open one (a second tab opened it):
        its rewind or its message would land in the wrong save."""
        shown = self.headers.get("X-Axiom-Save", "")
        session = ACTIVE_SESSION
        if shown and session is not None and shown != session._save_id:
            self.send_error_json(409, "Another game was opened in another tab. Reload this page.")
            return False
        return True

    def do_OPTIONS(self):
        if not self._security_guard():
            return
        self.send_response(200)
        self.send_cors_headers()
        self.end_headers()

    def do_GET(self):
        if not self._security_guard():
            return
        parsed_url = urllib.parse.urlparse(self.path)
        path = parsed_url.path

        # Handle API routes
        if path.startswith("/api/"):
            self.handle_api_get(path, parsed_url.query)
            return

        # Serve static files
        if path == "/":
            self.serve_file(WEB_DIR / "index.html", "text/html; charset=utf-8", {"Content-Security-Policy": _PAGE_POLICY})
        elif path == "/style.css":
            self.serve_file(WEB_DIR / "style.css", "text/css")
        elif path == "/app.js":
            self.serve_file(WEB_DIR / "app.js", "application/javascript")
        elif path.startswith("/assets/"):
            # Serve game assets (illustrations, etc.) from dynamic data root / assets
            rel_path = urllib.parse.unquote(path[len("/assets/"):])
            assets_root = _get_assets_base_dir()
            target_file = assets_root / rel_path
            # Resolve to prevent directory traversal
            try:
                target_file = target_file.resolve()
                content_type = _IMAGE_CONTENT_TYPES.get(target_file.suffix.lower(), "application/octet-stream")
                if target_file.is_file() and target_file.is_relative_to(assets_root.resolve()):
                    self.serve_file(target_file, content_type)
                else:
                    self.send_error_json(404, "Asset not found")
            except Exception:
                self.send_error_json(404, "Asset error")
        elif path.startswith("/audio/"):
            # Serve repo-bundled ambiance tracks from assets/audio/<tag>/<file>.
            rel_path = urllib.parse.unquote(path[len("/audio/"):])
            target_file = AUDIO_ASSETS_DIR / rel_path
            try:
                target_file = target_file.resolve()
                content_type = _AUDIO_CONTENT_TYPES.get(target_file.suffix.lower())
                if content_type and target_file.is_file() and target_file.is_relative_to(AUDIO_ASSETS_DIR.resolve()):
                    self.serve_file(target_file, content_type)
                else:
                    self.send_error_json(404, "Audio track not found")
            except Exception:
                self.send_error_json(404, "Audio track error")
        else:
            self.send_error_json(404, "Not Found")

    def do_POST(self):
        if not self._security_guard():
            return
        parsed_url = urllib.parse.urlparse(self.path)
        path = parsed_url.path

        if path.startswith("/api/"):
            ctype = self.headers.get("Content-Type", "")
            if ctype.startswith("multipart/form-data"):
                try:
                    fields, files = self._parse_multipart()
                except ValueError as exc:
                    self.send_error_json(400, str(exc))
                    return
                except Exception as exc:
                    self.send_error_json(400, f"Invalid multipart body: {exc}")
                    return
                self.handle_api_upload(path, fields, files)
                return

            try:
                content_length = int(self.headers.get("Content-Length", 0) or 0)
            except ValueError:
                self.send_error_json(400, "Invalid Content-Length header")
                return
            if content_length < 0 or content_length > _MAX_JSON_BODY_BYTES:
                self.send_error_json(413, "Request payload too large")
                return
            body = self.rfile.read(content_length).decode("utf-8") if content_length > 0 else ""

            payload = {}
            if body:
                try:
                    payload = json.loads(body)
                except json.JSONDecodeError:
                    self.send_error_json(400, "Invalid JSON payload")
                    return

            if not isinstance(payload, dict):
                self.send_error_json(400, "The payload must be a JSON object")
                return
            try:
                self.handle_api_post(path, payload)
            except (AttributeError, KeyError, TypeError, ValueError) as exc:
                logger.exception("Invalid payload for %s", path)
                self.send_error_json(400, f"Invalid payload: {exc}")
        else:
            self.send_error_json(404, "Not Found")

    def _parse_multipart(self):
        """Parse multipart/form-data into (fields, files) dicts.

        files[name] = {filename, data}. Rejects bodies over 80 MB.
        """
        from email import message_from_bytes
        from email.policy import default as email_policy

        length = int(self.headers.get("Content-Length", 0) or 0)
        if length > 80 * 1024 * 1024:
            raise ValueError("Upload too large (max 80 MB)")
        raw = self.rfile.read(length)
        header = f"Content-Type: {self.headers.get('Content-Type')}\r\nMIME-Version: 1.0\r\n\r\n"
        msg = message_from_bytes(header.encode("utf-8") + raw, policy=email_policy)
        fields: dict = {}
        files: dict = {}
        parts = list(msg.iter_parts()) if msg.is_multipart() else [msg]
        for part in parts:
            name = part.get_param("name", header="content-disposition")
            if not name:
                continue
            filename = part.get_param("filename", header="content-disposition")
            payload = part.get_payload(decode=True)
            if payload is None:
                payload = b""
            if filename:
                files[name] = {"filename": str(filename), "data": payload}
            else:
                fields[name] = payload.decode("utf-8", errors="replace")
        return fields, files

    def send_download(self, file_path: Path, filename: str, content_type: str = "application/octet-stream"):
        data = Path(file_path).read_bytes()
        safe_filename = Path(filename).name.replace('"', "_").replace("\r", "").replace("\n", "")
        self.send_response(200)
        self.send_cors_headers()
        self.send_header("Content-Type", content_type)
        plain = safe_filename.encode("ascii", "replace").decode().replace("?", "_")
        self.send_header("Content-Disposition",
                         f"attachment; filename=\"{plain}\"; filename*=UTF-8''{urllib.parse.quote(safe_filename)}")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def serve_file(self, file_path: Path, content_type: str, headers: dict[str, str] | None = None):
        if not file_path.exists():
            self.send_error_json(404, f"File not found: {file_path.name}")
            return
        try:
            content = file_path.read_bytes()
            self.send_response(200)
            self.send_cors_headers()
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(content)))
            self.send_header("X-Content-Type-Options", "nosniff")
            for name, value in (headers or {}).items():
                self.send_header(name, value)
            self.end_headers()
            self.wfile.write(content)
        except Exception as exc:
            self.send_error_json(500, f"Error serving file: {exc}")

    def send_json(self, data, status=200):
        try:
            content = json.dumps(data).encode("utf-8")
            self.send_response(status)
            self.send_cors_headers()
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(content)))
            self.end_headers()
            self.wfile.write(content)
        except Exception as exc:
            self.send_error_json(500, f"Serialization error: {exc}")

    def send_error_json(self, status, message):
        self.send_json({"error": message}, status)

    def _require_active_session(self) -> bool:
        if not ACTIVE_SESSION:
            self.send_error_json(400, "No active session loaded")
            return False
        return True

    def _reject_if_turn_busy(self) -> bool:
        """409 while a turn runs: a mod toggled or memory edited mid-step would
        change what the running turn reads and writes. Returns True if rejected."""
        with TURN_BUSY_LOCK:
            busy = TURN_BUSY
        if busy:
            self.send_error_json(409, "A turn is in progress; try again when it is over")
        return busy

    def _handle_memory_fact_mutation(self, payload: dict) -> None:
        if not self._require_active_session():
            return
        if self._reject_if_turn_busy():
            return
        reg = getattr(ACTIVE_SESSION, "kernel_registry", None)
        if reg and not reg.get_service("living_memory"):
            self.send_json({"status": "disabled", "disabled": True, "error": "Living memory mod not loaded", "memory": build_memory_snapshot()})
            return
        action = (payload.get("action") or "").strip().lower()
        try:
            from mods.axiom.living_memory.facts import Fact, delete_fact, insert_facts, update_fact
        except ImportError:
            self.send_error_json(404, "Living memory mod not loaded")
            return

        try:
          with ACTIVE_SESSION_LOCK:
            db = ACTIVE_SESSION._db_path
            sid = ACTIVE_SESSION._save_id
            if action == "create":
                statement = (payload.get("statement") or "").strip()
                if not statement:
                    self.send_error_json(400, "Missing statement")
                    return
                turn = int(getattr(ACTIVE_SESSION, "_turn_id", 0) or 0)
                entities = payload.get("entities") or []
                if isinstance(entities, str):
                    entities = [e.strip() for e in entities.split(",") if e.strip()]
                ids = insert_facts(
                    db, sid, turn,
                    [Fact(
                        statement=statement,
                        fact_type=payload.get("fact_type") or "world",
                        entities=list(entities),
                    )],
                )
                self.send_json({"status": "success", "fact_id": ids[0] if ids else None,
                                "memory": build_memory_snapshot()})
            elif action == "update":
                fact_id = payload.get("fact_id")
                if fact_id is None:
                    self.send_error_json(400, "Missing fact_id")
                    return
                ok = update_fact(
                    db, sid, int(fact_id),
                    statement=payload.get("statement"),
                    fact_type=payload.get("fact_type"),
                    entities=payload.get("entities"),
                )
                if not ok:
                    self.send_error_json(404, "Fact not found or invalid update")
                    return
                self.send_json({"status": "success", "memory": build_memory_snapshot()})
            elif action == "delete":
                fact_id = payload.get("fact_id")
                if fact_id is None:
                    self.send_error_json(400, "Missing fact_id")
                    return
                if not delete_fact(db, sid, int(fact_id)):
                    self.send_error_json(404, "Fact not found")
                    return
                self.send_json({"status": "success", "memory": build_memory_snapshot()})
            else:
                self.send_error_json(400, "action must be create|update|delete")
        except Exception as exc:
            self.send_error_json(500, str(exc))

    def _handle_memory_belief_mutation(self, payload: dict) -> None:
        if not self._require_active_session():
            return
        if self._reject_if_turn_busy():
            return
        reg = getattr(ACTIVE_SESSION, "kernel_registry", None)
        if reg and not reg.get_service("living_memory"):
            self.send_json({"status": "disabled", "disabled": True, "error": "Living memory mod not loaded", "memory": build_memory_snapshot()})
            return
        action = (payload.get("action") or "").strip().lower()
        try:
            from mods.axiom.living_memory.observations import delete_observation, update_observation
        except ImportError:
            self.send_error_json(404, "Living memory mod not loaded")
            return

        try:
          with ACTIVE_SESSION_LOCK:
            db = ACTIVE_SESSION._db_path
            sid = ACTIVE_SESSION._save_id
            if action == "update":
                oid = payload.get("observation_id")
                if oid is None:
                    self.send_error_json(400, "Missing observation_id")
                    return
                ok = update_observation(
                    db, sid, int(oid),
                    statement=payload.get("statement"),
                    subject=payload.get("subject"),
                )
                if not ok:
                    self.send_error_json(404, "Belief not found or invalid update")
                    return
                self.send_json({"status": "success", "memory": build_memory_snapshot()})
            elif action == "delete":
                oid = payload.get("observation_id")
                if oid is None:
                    self.send_error_json(400, "Missing observation_id")
                    return
                if not delete_observation(db, sid, int(oid)):
                    self.send_error_json(404, "Belief not found")
                    return
                self.send_json({"status": "success", "memory": build_memory_snapshot()})
            else:
                self.send_error_json(400, "action must be update|delete")
        except Exception as exc:
            self.send_error_json(500, str(exc))

    def _handle_memory_model_mutation(self, payload: dict) -> None:
        if not self._require_active_session():
            return
        if self._reject_if_turn_busy():
            return
        reg = getattr(ACTIVE_SESSION, "kernel_registry", None)
        if reg and not reg.get_service("living_memory"):
            self.send_json({"status": "disabled", "disabled": True, "error": "Living memory mod not loaded", "memory": build_memory_snapshot()})
            return
        action = (payload.get("action") or "").strip().lower()
        try:
            from mods.axiom.living_memory.mental_models import delete_mental_model, update_mental_model
        except ImportError:
            self.send_error_json(404, "Living memory mod not loaded")
            return

        try:
          with ACTIVE_SESSION_LOCK:
            db = ACTIVE_SESSION._db_path
            sid = ACTIVE_SESSION._save_id
            if action == "update":
                mid = payload.get("model_id")
                if mid is None:
                    self.send_error_json(400, "Missing model_id")
                    return
                ok = update_mental_model(
                    db, sid, int(mid),
                    summary=payload.get("summary"),
                    subject=payload.get("subject"),
                )
                if not ok:
                    self.send_error_json(404, "Mental model not found or invalid update")
                    return
                self.send_json({"status": "success", "memory": build_memory_snapshot()})
            elif action == "delete":
                mid = payload.get("model_id")
                if mid is None:
                    self.send_error_json(400, "Missing model_id")
                    return
                if not delete_mental_model(db, sid, int(mid)):
                    self.send_error_json(404, "Mental model not found")
                    return
                self.send_json({"status": "success", "memory": build_memory_snapshot()})
            else:
                self.send_error_json(400, "action must be update|delete")
        except Exception as exc:
            self.send_error_json(500, str(exc))

    # ── API GET Handlers ──
    def handle_api_get(self, path: str, query_str: str):
        global ACTIVE_SESSION
        query_params = urllib.parse.parse_qs(query_str)
        
        if path == "/api/translations":
            # Load translation dictionary for configured language
            try:
                cfg = load_config()
                # ?lang= : the first launch shows a language before anything is saved
                lang = query_params.get("lang", [""])[0] or getattr(cfg, "language", "en")
                dicts = get_translations_dict()
                lang_dict = dicts.get(lang, dicts.get("en", {}))
                from axiom import version_name
                self.send_json({**lang_dict, "axiom_version": version_name()})
            except Exception as exc:
                self.send_error_json(500, str(exc))

        elif path == "/api/settings":
            try:
                cfg = load_config()
                self.send_json(cfg.__dict__)
            except Exception as exc:
                self.send_error_json(500, str(exc))

        elif path == "/api/mods":
            try:
                overview = _build_mods_overview(load_config())
                self.send_json(overview["mods"])
            except Exception as exc:
                self.send_error_json(500, str(exc))

        elif path == "/api/mods/overview":
            try:
                self.send_json(_build_mods_overview(load_config()))
            except Exception as exc:
                self.send_error_json(500, str(exc))

        elif path == "/api/mods/patches":
            try:
                from axiom.kernel.patcher import get_active_patches
                patches = [
                    {
                        "mod_id": p.mod_id,
                        "target": p.target,
                        "kind": p.kind,
                        "priority": p.priority,
                    }
                    for p in get_active_patches()
                ]
                self.send_json({"patches": patches})
            except Exception as exc:
                self.send_error_json(500, str(exc))

        elif path == "/api/stores":
            from axiom.kernel.stores import added_stores
            self.send_json({"stores": added_stores()})

        elif path == "/api/stores/mods":
            from axiom.kernel import stores
            address = urllib.parse.parse_qs(query_str).get("address", [""])[0]
            if address not in [s["address"] for s in stores.added_stores()]:
                self.send_error_json(404, "Unknown store")
                return
            store, problem = _read_store(address)
            self.send_json({"mods": stores.offered(store) if store else [], "problem": problem,
                            "description": store.description if store else ""})

        elif path == "/api/store/search":
            try:
                from axiom.kernel.store import search_store
                from axiom.cli.mods_cmd import discover_installed_mods
                params = urllib.parse.parse_qs(query_str)
                query = params.get("q", [""])[0]
                repo = params.get("repo", [None])[0]
                ok_repo, repo_err = _validate_store_repo_url(repo)
                if not ok_repo:
                    self.send_error_json(403, repo_err)
                    return
                results = search_store(query, repo_url=repo)

                installed = {m.id: m.version for m, _ in discover_installed_mods()}
                items = []
                for e in results:
                    is_inst = e.id in installed
                    has_update = False
                    if is_inst:
                        try:
                            from packaging.version import Version
                            has_update = Version(e.version) > Version(installed[e.id])
                        except Exception:
                            has_update = e.version != installed[e.id]
                    items.append({
                        "id": e.id,
                        "version": e.version,
                        "name": e.name,
                        "description": e.description,
                        "author": e.author,
                        "download_url": e.download_url,
                        "sha256": e.sha256,
                        "dependencies": e.dependencies,
                        "python_requires": e.python_requires,
                        "provides": e.provides,
                        "installed": is_inst,
                        "installed_version": installed.get(e.id),
                        "has_update": has_update,
                    })
                self.send_json(items)
            except Exception as exc:
                self.send_error_json(500, str(exc))

        elif path == "/api/personas":


            try:
                # load_config() ensures GLOBAL_DB_FILE is provisioned (lazy
                # create_global_db), same as every Qt entry point that touches personas.
                load_config()
                from axiom.config import _resolve_global_db_file
                GLOBAL_DB_FILE = _resolve_global_db_file()
                with get_connection(str(GLOBAL_DB_FILE)) as conn:
                    rows = conn.execute("SELECT persona_id, name, description FROM Global_Personas;").fetchall()
                self.send_json([{"persona_id": r["persona_id"], "name": r["name"], "description": r["description"]} for r in rows])
            except Exception as exc:
                self.send_error_json(500, str(exc))

        elif path == "/api/universes":
            try:
                # Scan universes directory dynamically (honours AXIOM_DATA_DIR)
                universes_dir = get_universes_dir()
                universes_dir.mkdir(parents=True, exist_ok=True)
                universes = []
                for p in universes_dir.glob("*"):
                    if p.suffix == ".db" or (p.is_dir() and not p.name.startswith(".")):
                        # Load saves (compile fresh folder universes on demand)
                        db_path = p
                        uni_error = ""
                        if p.is_dir():
                            try:
                                db_path = _ensure_universe_db(p)
                            except Exception as exc:
                                uni_error = str(exc)
                                db_path = p / ".axiom-cache" / "universe.db"
                        
                        saves = []
                        uni_name = p.stem
                        uni_desc = ""
                        
                        if db_path.exists():
                            try:
                                # Same source as the Qt Hub (workers LoadSavesTask):
                                # separate ~/AxiomAI/saves/<universe>/ files + legacy
                                # rows still embedded in the universe db.
                                saves = list_saves(str(db_path))
                                for s in saves:
                                    if "turn_id" not in s or s["turn_id"] is None:
                                        sdb = s.get("db_path") or str(db_path)
                                        try:
                                            s["turn_id"] = get_max_turn_id(sdb, s["save_id"])
                                        except Exception:
                                            s["turn_id"] = 0
                                # Fetch meta info
                                with get_connection(str(db_path)) as conn:
                                    row = conn.execute("SELECT value FROM Universe_Meta WHERE key='universe_name';").fetchone()
                                    if row:
                                        uni_name = row[0]
                                    row = conn.execute("SELECT value FROM Universe_Meta WHERE key='universe_description';").fetchone()
                                    if row:
                                        from axiom.translations import translated_text
                                        uni_desc = translated_text(conn, "description", row[0])
                            except Exception:
                                pass
                        
                        universes.append({
                            "name": uni_name,
                            "description": uni_desc,
                            "path": str(p),
                            "is_folder": p.is_dir(),
                            "error": uni_error,
                            "saves": saves
                        })
                self.send_json(universes)
            except Exception as exc:
                self.send_error_json(500, str(exc))

        elif path == "/api/setup/questions":
            uni_path = query_params.get("universe", [None])[0]
            if not uni_path:
                self.send_error_json(400, "Missing 'universe' parameter")
                return
            if not _is_confined_universe_path(uni_path, allow_bundled=True):
                self.send_error_json(403, "Universe path must stay within the universes directory")
                return
            
            db_path = _ensure_universe_db(uni_path)

            if not db_path.exists():
                self.send_json({"questions": []})
                return

            try:
                questions = []
                with get_connection(str(db_path)) as conn:
                    # Select setup questions from db
                    rows = conn.execute("SELECT setup_id, question, type, options, max_selections, priority FROM Story_Setup ORDER BY priority ASC;").fetchall()
                    for r in rows:
                        questions.append({
                            "setup_id": r["setup_id"],
                            "question": r["question"],
                            "type": r["type"],
                            "options": r["options"],
                            "max_selections": r["max_selections"],
                            "priority": r["priority"]
                        })
                    from axiom.translations import translate_questions
                    questions = translate_questions(conn, questions)
                    players = conn.execute(
                        "SELECT COUNT(*) FROM Entities WHERE entity_role = 'player' OR entity_type = 'player';").fetchone()[0]
                    meta = dict(conn.execute("SELECT key, value FROM Universe_Meta WHERE key LIKE 'companion%';").fetchall())
                companion = str(meta.get("companion_mode_enabled", meta.get("companion_enabled", ""))).lower() in ("1", "true")
                self.send_json({"questions": questions, "players": players, "companion": companion})
            except Exception as exc:
                self.send_error_json(500, str(exc))

        elif path == "/api/saves/export":
            uni_path = query_params.get("universe", [None])[0]
            save_id = query_params.get("save_id", [None])[0]
            if not uni_path or not save_id:
                self.send_error_json(400, "Missing parameters")
                return
            if not _is_confined_universe_path(uni_path, allow_bundled=True):
                self.send_error_json(403, "Universe path must stay within the universes directory")
                return

            db_path = Path(uni_path)
            if db_path.is_dir():
                db_path = db_path / ".axiom-cache" / "universe.db"

            try:
                from axiom.saves import export_save_state
                from axiom.savestore import resolve_save_db
                
                db = resolve_save_db(str(db_path), save_id) or str(db_path)
                
                import tempfile
                tmp_fd, tmp_name = tempfile.mkstemp(suffix=".toml")
                os.close(tmp_fd)
                tmp_path = Path(tmp_name)
                
                try:
                    export_save_state(db, save_id, tmp_path)
                    toml_content = tmp_path.read_text(encoding="utf-8")
                finally:
                    tmp_path.unlink(missing_ok=True)
                
                self.send_json({"toml": toml_content})
            except Exception as exc:
                self.send_error_json(500, str(exc))

        elif path == "/api/saves/state":
            uni_path = query_params.get("universe", [""])[0]
            save_id = query_params.get("save_id", [""])[0]
            db_hint = query_params.get("db", [""])[0]
            if not save_id:
                self.send_error_json(400, "Missing save_id")
                return
            if uni_path and not _is_confined_universe_path(uni_path, allow_bundled=True):
                self.send_error_json(403, "Universe path must stay within the universes directory")
                return
            db_path = Path(uni_path) if uni_path else None
            if db_path and db_path.is_dir():
                db_path = db_path / ".axiom-cache" / "universe.db"
            try:
                from axiom.saves import materialize_state
                from axiom.savestore import find_save_db
                from axiom.schema import migrate_schema
                db = None
                if db_hint:
                    if not _is_confined_save_db_path(db_hint):
                        self.send_error_json(403, "Save database path is outside allowed AxiomAI directories")
                        return
                    hinted = Path(db_hint)
                    if hinted.is_file() and hinted.suffix == ".db":
                        db = str(hinted)
                if not db and db_path:
                    db = resolve_save_db(str(db_path), save_id)
                if not db:
                    db = find_save_db(save_id)
                if not db:
                    self.send_error_json(404, f"Save not found: {save_id}")
                    return
                migrate_schema(db)
                state = materialize_state(db, save_id)
                entities = []
                meta = state.get("entity_meta") or {}
                for eid, stats in (state.get("entities") or {}).items():
                    info = meta.get(eid) or {}
                    entities.append({
                        "entity_id": eid,
                        "name": info.get("name") or eid,
                        "entity_type": info.get("entity_type") or "npc",
                        "entity_role": info.get("entity_role") or info.get("entity_type") or "npc",
                        "stats": stats,
                    })
                # Stat catalog + links so the editor can hide unlinked stats.
                stat_defs = []
                types = []
                with get_connection(db) as conn:
                    applies: dict[str, list[str]] = {}
                    try:
                        for lr in conn.execute("SELECT stat_id, type_id FROM Stat_Type_Links;"):
                            applies.setdefault(lr["stat_id"], []).append(lr["type_id"])
                    except Exception:
                        applies = {}
                    for r in conn.execute(
                        "SELECT stat_id, name, value_type, description FROM Stat_Definitions;"
                    ):
                        stat_defs.append({
                            "stat_id": r["stat_id"],
                            "name": r["name"],
                            "value_type": r["value_type"],
                            "description": r["description"] or "",
                            "applies_to": applies.get(r["stat_id"], []),
                        })
                    try:
                        for t in conn.execute(
                            "SELECT type_id, name, role, is_builtin FROM Entity_Types "
                            "ORDER BY is_builtin DESC, name;"
                        ):
                            types.append({
                                "type_id": t["type_id"],
                                "name": t["name"],
                                "role": t["role"],
                                "is_builtin": bool(t["is_builtin"]),
                            })
                    except Exception:
                        types = []
                self.send_json({
                    "save": state.get("save") or {},
                    "point": state.get("point") or {},
                    "entities": entities,
                    "inventory": state.get("inventory") or [],
                    "session_lore": state.get("session_lore") or [],
                    "modifiers": state.get("modifiers") or [],
                    "stat_definitions": stat_defs,
                    "entity_types": types,
                    "toml": None,
                    "db_path": db,
                })
            except Exception as exc:
                self.send_error_json(500, str(exc))

        elif path == "/api/session/map":
            if not self._require_active_session():
                return
            try:
                from axiom.player_map import known_map
                with ACTIVE_SESSION_LOCK:
                    self.send_json(known_map(
                        ACTIVE_SESSION._db_path, ACTIVE_SESSION._save_id, resolve_player_entity_id(ACTIVE_SESSION)))
            except Exception as exc:
                self.send_error_json(500, str(exc))

        elif path == "/api/help":
            self.send_json(help_contents())

        elif path == "/api/options":
            service = _options_service()
            self.send_json(_options_table(service, load_config()) if service is not None else None)

        elif path == "/api/session/names":
            if not self._require_active_session():
                return
            try:
                self.send_json(session_names(ACTIVE_SESSION._db_path))
            except Exception as exc:
                self.send_error_json(500, str(exc))

        elif path == "/api/ai/status":
            self.send_json(ai_status(load_config()))

        elif path == "/api/session/checkpoints":
            if not ACTIVE_SESSION:
                self.send_error_json(400, "No active session loaded")
                return
            try:
                chk = ACTIVE_SESSION.list_checkpoints()
                self.send_json(chk)
            except Exception as exc:
                self.send_error_json(500, str(exc))

        elif path == "/api/session/inventory":
            if not ACTIVE_SESSION:
                self.send_error_json(400, "No active session loaded")
                return
            try:
                # The axiom.inventory mod's (an empty tree when it is off).
                inv_service = ACTIVE_SESSION.kernel_registry.get_service("inventory")
                tree = (
                    inv_service.load_tree(ACTIVE_SESSION._db_path, ACTIVE_SESSION._save_id)
                    if inv_service is not None else []
                )
                names = {}
                with get_connection(ACTIVE_SESSION._db_path) as conn:
                    for r in conn.execute("SELECT entity_id, name FROM Entities;"):
                        names[r["entity_id"]] = r["name"]
                    try:
                        for r in conn.execute("SELECT location_id, name FROM Locations;"):
                            names[r["location_id"]] = r["name"]
                    except Exception:
                        pass
                self.send_json({"tree": tree, "names": names})
            except Exception as exc:
                self.send_error_json(500, str(exc))

        elif path == "/api/session/memory":
            if not ACTIVE_SESSION:
                self.send_error_json(400, "No active session loaded")
                return
            try:
                self.send_json(build_memory_snapshot())
            except Exception as exc:
                self.send_error_json(500, str(exc))

        elif path == "/api/session/lore":
            query = query_params.get("query", [""])[0]
            if not query:
                self.send_json({"answer": ""})
                return
            if not ACTIVE_SESSION:
                self.send_error_json(400, "No active session loaded")
                return
            try:
                # Load structured lore book and global lore from DB
                with get_connection(ACTIVE_SESSION._db_path) as conn:
                    lore_rows = conn.execute(
                        "SELECT entry_id, category, name, keywords, content FROM Lore_Book;"
                    ).fetchall()
                    lore_book = [dict(r) for r in lore_rows]

                    meta_row = conn.execute(
                        "SELECT value FROM Universe_Meta WHERE key = 'global_lore';"
                    ).fetchone()
                    global_lore = meta_row["value"] if meta_row else ""

                from axiom.mini_dico import answer_lore_question
                
                # Retrieve configuration to respect LLM parameters
                cfg = load_config()
                temperature = getattr(cfg, "llm_temperature", 0.7)
                top_p = getattr(cfg, "llm_top_p", 1.0)

                # Ask the LLM the question scoped to this universe's lore
                answer = answer_lore_question(
                    llm=ACTIVE_SESSION._llm,
                    vector_memory=ACTIVE_SESSION._vector_memory,
                    question=query,
                    save_id=ACTIVE_SESSION._save_id,
                    lore_book=lore_book,
                    global_lore=global_lore,
                    temperature=temperature,
                    top_p=top_p,
                    db_path=ACTIVE_SESSION._db_path,
                )

                self.send_json({"answer": answer})
            except Exception as exc:
                self.send_error_json(500, str(exc))

        elif path == "/api/creator/check":
            uni_path = query_params.get("universe", [""])[0]
            if not _is_confined_universe_path(uni_path, allow_bundled=True):
                self.send_error_json(403, "Universe path must stay within the universes directory")
                return
            from axiom.world_check import check_world
            db_path = Path(uni_path)
            if db_path.is_dir():
                db_path = db_path / ".axiom-cache" / "universe.db"
            try:
                self.send_json([{"key": key, "values": values} for key, values in check_world(str(db_path))])
            except Exception as exc:
                self.send_error_json(500, str(exc))

        elif path == "/api/creator/data":
            uni_path = query_params.get("universe", [None])[0]
            if not uni_path:
                self.send_error_json(400, "Missing 'universe' parameter")
                return
            if not _is_confined_universe_path(uni_path, allow_bundled=True):
                self.send_error_json(403, "Universe path must stay within the universes directory")
                return
            
            db_path = Path(uni_path)
            if db_path.is_dir():
                # Folder universes: compile/refresh cache if missing or stale
                # (same as Hub/play). Creator used to 404 after a cache wipe.
                try:
                    from axiom.dev import ensure_compiled
                    db_path = ensure_compiled(db_path)
                except Exception as exc:
                    self.send_error_json(500, f"Failed to compile universe: {exc}")
                    return
            elif not db_path.exists():
                self.send_error_json(404, "Universe database not compiled or missing.")
                return

            try:
                # Load all Creator Studio tables
                data = {
                    "is_folder": Path(uni_path).is_dir(),
                    "metadata": {},
                    "stats": [],
                    "entities": [],
                    "locations": [],
                    "connections": [],
                    "rules": [],
                    "events": [],
                    "setup_questions": [],
                    "lore": [],
                    "stat_presets": {},
                    "files": []
                }
                
                # Fetch metadata
                with get_connection(str(db_path)) as conn:
                    # Metadata keys
                    meta_rows = conn.execute("SELECT key, value FROM Universe_Meta;").fetchall()
                    for r in meta_rows:
                        data["metadata"][r["key"]] = r["value"]
                        if r["key"] == "calendar_config":
                            from axiom.universe_format import calendar_from_meta
                            data["calendar"] = calendar_from_meta(r["value"])
                        
                    # Stats
                    applies: dict[str, list[str]] = {}
                    try:
                        for lr in conn.execute("SELECT stat_id, type_id FROM Stat_Type_Links;"):
                            applies.setdefault(lr["stat_id"], []).append(lr["type_id"])
                    except Exception:
                        applies = {}
                    stats_rows = conn.execute("SELECT stat_id, name, value_type, description, parameters FROM Stat_Definitions;").fetchall()
                    for r in stats_rows:
                        data["stats"].append({
                            "stat_id": r["stat_id"],
                            "name": r["name"],
                            "value_type": r["value_type"],
                            "description": r["description"],
                            "parameters": json.loads(r["parameters"]) if r["parameters"] else {},
                            "applies_to": applies.get(r["stat_id"], []),
                        })
                    data["entity_types"] = []
                    try:
                        for t in conn.execute(
                            "SELECT type_id, name, role, description, is_builtin "
                            "FROM Entity_Types ORDER BY is_builtin DESC, name;"
                        ):
                            data["entity_types"].append({
                                "type_id": t["type_id"],
                                "name": t["name"],
                                "role": t["role"],
                                "description": t["description"] or "",
                                "is_builtin": bool(t["is_builtin"]),
                            })
                    except Exception:
                        data["entity_types"] = [
                            {"type_id": "player", "name": "Player", "role": "player", "is_builtin": True},
                            {"type_id": "npc", "name": "NPC", "role": "npc", "is_builtin": True},
                            {"type_id": "faction", "name": "Faction", "role": "faction", "is_builtin": True},
                            {"type_id": "world", "name": "World", "role": "world", "is_builtin": True},
                        ]
                        
                    # Entities
                    ent_rows = conn.execute("SELECT entity_id, entity_type, name, description, is_active FROM Entities;").fetchall()
                    for r in ent_rows:
                        # Fetch initial stats
                        stats = {}
                        s_rows = conn.execute("SELECT stat_key, stat_value FROM Entity_Stats WHERE entity_id=?;", (r["entity_id"],)).fetchall()
                        for s in s_rows:
                            stats[s["stat_key"]] = s["stat_value"]
                        data["entities"].append({
                            "entity_id": r["entity_id"],
                            "entity_type": r["entity_type"],
                            "name": r["name"],
                            "description": r["description"],
                            "is_active": bool(r["is_active"]),
                            "stats": stats
                        })
                        
                    # Map locations
                    loc_rows = conn.execute("SELECT location_id, name, scale, parent_id, description, x, y FROM Locations;").fetchall()
                    for r in loc_rows:
                        data["locations"].append({
                            "location_id": r["location_id"],
                            "name": r["name"],
                            "scale": r["scale"],
                            "parent_id": r["parent_id"],
                            "description": r["description"],
                            "x": r["x"],
                            "y": r["y"]
                        })
                        
                    # Map connections
                    conn_rows = conn.execute("SELECT source_id, target_id, distance_km FROM Location_Connections;").fetchall()
                    for r in conn_rows:
                        data["connections"].append({
                            "source_id": r["source_id"],
                            "target_id": r["target_id"],
                            "distance_km": r["distance_km"]
                        })

                    # Rules
                    rule_rows = conn.execute("SELECT rule_id, priority, target_entity, conditions, actions FROM Rules;").fetchall()
                    for r in rule_rows:
                        data["rules"].append({
                            "rule_id": r["rule_id"],
                            "priority": r["priority"],
                            "target_entity": r["target_entity"],
                            "conditions": json.loads(r["conditions"]) if r["conditions"] else [],
                            "actions": json.loads(r["actions"]) if r["actions"] else []
                        })
                        
                    # Calendar events
                    ev_rows = conn.execute("SELECT event_id, trigger_minute, title, description FROM Scheduled_Events;").fetchall()
                    for r in ev_rows:
                        data["events"].append({
                            "event_id": r["event_id"],
                            "trigger_minute": r["trigger_minute"],
                            "title": r["title"],
                            "description": r["description"]
                        })

                    # Setup Questions
                    setup_rows = conn.execute("SELECT setup_id, question, type, options, max_selections, priority FROM Story_Setup;").fetchall()
                    for r in setup_rows:
                        data["setup_questions"].append({
                            "setup_id": r["setup_id"],
                            "question": r["question"],
                            "type": r["type"],
                            "options": json.loads(r["options"]) if r["options"] else [],
                            "max_selections": r["max_selections"],
                            "priority": r["priority"]
                        })

                    # Lore Book
                    lore_rows = conn.execute("SELECT entry_id, category, name, keywords, content FROM Lore_Book;").fetchall()
                    for r in lore_rows:
                        data["lore"].append({
                            "entry_id": r["entry_id"],
                            "category": r["category"],
                            "name": r["name"],
                            "keywords": r["keywords"],
                            "text": r["content"]
                        })

                # Presets
                try:
                    from axiom.presets import translated_presets
                    data["stat_presets"] = translated_presets(tr)
                except ImportError:
                    pass

                # Files list if folder
                if Path(uni_path).is_dir():
                    files = []
                    for f in Path(uni_path).glob("**/*"):
                        if f.is_file() and f.suffix in (".toml", ".md", ".json") and ".axiom-cache" not in f.parts and ".git" not in f.parts:
                            files.append({
                                "rel_path": str(f.relative_to(uni_path)),
                                "size": f.stat().st_size
                            })
                    data["files"] = files

                self.send_json(data)
            except Exception as exc:
                self.send_error_json(500, str(exc))

        elif path == "/api/creator/file":
            uni_path = query_params.get("universe", [None])[0]
            rel_path = query_params.get("rel_path", [None])[0]
            if not uni_path or not rel_path:
                self.send_error_json(400, "Missing parameters")
                return
            if not _is_confined_universe_path(uni_path, allow_bundled=True):
                self.send_error_json(403, "Universe path must stay within the universes directory")
                return
            try:
                uni_root = Path(uni_path).resolve()
                target = (uni_root / rel_path).resolve()
                if not target.is_relative_to(uni_root):
                    self.send_error_json(404, "File not found")
                    return
                if target.is_file():
                    content = target.read_text(encoding="utf-8")
                    self.send_json({"content": content})
                else:
                    self.send_error_json(404, "File not found")
            except Exception as exc:
                self.send_error_json(500, str(exc))

        elif path == "/api/diagnostic":
            run_tests = query_params.get("tests", ["false"])[0].lower() == "true"
            try:
                from tools.diagnostic import run_diagnostics, format_report
                sections = run_diagnostics(run_tests=run_tests, offline=False)
                self.send_json({"report": format_report(sections)})
            except Exception as exc:
                self.send_error_json(500, str(exc))

        elif path == "/api/audio/track":
            tag = query_params.get("tag", [""])[0]
            if not tag:
                self.send_error_json(400, "Missing 'tag' parameter")
                return
            try:
                track = pick_ambiance_track(tag)
                self.send_json({"tag": tag, "file": track})
            except Exception as exc:
                self.send_error_json(500, str(exc))

        elif path == "/api/session/timeline":
            from axiom.kernel.loader import is_mod_usable
            if not is_mod_usable("axiom.time", load_config()):
                self.send_json([])
                return
            if not ACTIVE_SESSION:
                self.send_error_json(400, "No active session loaded")
                return
            try:
                service = ACTIVE_SESSION.kernel_registry.get_service("time")
                self.send_json(service.timeline(ACTIVE_SESSION._db_path, ACTIVE_SESSION._save_id) if service else [])
            except Exception as exc:
                self.send_error_json(500, str(exc))

        elif path == "/api/models":
            try:
                cfg = load_config()
                from axiom.session import resolve_llm_backend
                llm = resolve_llm_backend(cfg)
                list_models = getattr(llm, "list_models", None)
                models = list_models() if callable(list_models) else []
                self.send_json({"models": list(models or [])})
            except Exception as exc:
                logger.warning("Model listing failed: %s", exc)
                self.send_json({"models": [], "error": str(exc)})

        elif path == "/api/universe/params":
            uni_path = query_params.get("universe", [None])[0]
            if uni_path and not _is_confined_universe_path(uni_path, allow_bundled=True):
                self.send_error_json(403, "Universe path must stay within the universes directory")
                return
            db_path = _resolve_universe_db_path(uni_path)
            if not db_path:
                self.send_error_json(400, "Missing universe (and no active session)")
                return
            try:
                with get_connection(db_path) as conn:
                    rows = conn.execute(
                        "SELECT key, value FROM Universe_Meta "
                        "WHERE key IN ('llm_temperature', 'llm_top_p', 'llm_verbosity');"
                    ).fetchall()
                meta = {r["key"]: r["value"] for r in rows}
                self.send_json({
                    "llm_temperature": float(meta.get("llm_temperature") or load_config().llm_temperature),
                    "llm_top_p": float(meta.get("llm_top_p") or load_config().llm_top_p),
                    "llm_verbosity": meta.get("llm_verbosity") or resolve_session_verbosity(),
                })
            except Exception as exc:
                self.send_error_json(500, str(exc))

        elif path == "/api/universes/export":
            uni_path = query_params.get("universe", [None])[0]
            if not uni_path:
                self.send_error_json(400, "Missing 'universe' parameter")
                return
            if not _is_confined_universe_path(uni_path, allow_bundled=True):
                self.send_error_json(403, "Universe path must stay within the universes directory")
                return
            self._export_universe_file(uni_path)

        elif path == "/api/saves/pack":
            uni_path = query_params.get("universe", [None])[0]
            save_id = query_params.get("save_id", [None])[0]
            if not uni_path or not save_id:
                self.send_error_json(400, "Missing parameters")
                return
            if not _is_confined_universe_path(uni_path, allow_bundled=True):
                self.send_error_json(403, "Universe path must stay within the universes directory")
                return
            self._pack_save_file(uni_path, save_id)

        elif path == "/api/mods/web-extensions":
            # Panels, buttons and settings tabs contributed by mods (axiom.ui.web slots).
            web = _web_ui_service()
            if web is None:
                self.send_json({"side_panels": [], "action_buttons": [], "settings_tabs": []})
                return
            try:
                self.send_json({
                    "side_panels": web.render_side_panels(ACTIVE_SESSION) if ACTIVE_SESSION else [],
                    "action_buttons": web.get_action_buttons() if ACTIVE_SESSION else [],
                    "settings_tabs": web.get_settings_tabs(load_config()),
                })
            except Exception as exc:
                self.send_error_json(500, str(exc))

        elif path == "/api/session/integrity":
            if not ACTIVE_SESSION:
                self.send_error_json(400, "No active session loaded")
                return
            try:
                from axiom.events import EventSourcer
                ok, mismatches = EventSourcer(ACTIVE_SESSION._db_path).validate_integrity(
                    ACTIVE_SESSION._save_id
                )
                self.send_json({"ok": bool(ok), "mismatches": mismatches or {}})
            except Exception as exc:
                self.send_error_json(500, str(exc))

        else:
            self.send_error_json(404, "Not Found")

    # ── API POST Handlers ──
    def handle_api_post(self, path: str, payload: dict):
        global ACTIVE_SESSION, TURN_BUSY

        if path == "/api/settings":
            try:
                # Save config. The mods' settings are owned by the server (mods page,
                # mod settings tabs, Canon auto...): the browser's copy may be stale,
                # never let it overwrite them.
                import dataclasses
                valid_fields = {f.name for f in dataclasses.fields(AppConfig)}
                filtered = {k: v for k, v in payload.items() if k in valid_fields}
                filtered["mod_settings"] = load_config().mod_settings
                cfg = AppConfig(**filtered)
                save_config(cfg)

                # Re-load translations in case language changed
                from core.localization import reload_translations
                reload_translations()

                # Update live active session LLM immediately if loaded
                if ACTIVE_SESSION:
                    from axiom.session import resolve_llm_backend
                    with ACTIVE_SESSION_LOCK:
                        if ACTIVE_SESSION is not None:
                            ACTIVE_SESSION.config = cfg
                            try:
                                ACTIVE_SESSION._llm = resolve_llm_backend(cfg)
                            except Exception as llm_exc:
                                logger.warning("Could not refresh session LLM after settings save: %s", llm_exc)
                            try:
                                from axiom.config import resolve_time_model
                                ACTIVE_SESSION._time_llm = resolve_llm_backend(
                                    cfg, model_override=resolve_time_model(cfg)
                                )
                            except Exception:
                                ACTIVE_SESSION._time_llm = ACTIVE_SESSION._llm
                            if ACTIVE_SESSION._mode == "Companion":
                                try:
                                    from axiom.config import resolve_extraction_model
                                    ACTIVE_SESSION._hero_llm = resolve_llm_backend(cfg, model_override=resolve_extraction_model(cfg))
                                except Exception:
                                    ACTIVE_SESSION._hero_llm = ACTIVE_SESSION._llm

                self.send_json({"status": "success"})
            except Exception as exc:
                self.send_error_json(500, str(exc))

        elif path == "/api/personas":
            try:
                # Mirrors workers/db_tasks.py::SaveGlobalPersonasTask: replace the
                # whole Global_Personas table (small, editor-owned list).
                load_config()
                from axiom.config import _resolve_global_db_file
                GLOBAL_DB_FILE = _resolve_global_db_file()
                personas = payload.get("personas")
                if not isinstance(personas, list):
                    self.send_error_json(400, "'personas' must be a list")
                    return
                with get_connection(str(GLOBAL_DB_FILE)) as conn:
                    conn.execute("DELETE FROM Global_Personas;")
                    for p in personas:
                        conn.execute(
                            "INSERT INTO Global_Personas (persona_id, name, description) VALUES (?, ?, ?);",
                            (p["persona_id"], p.get("name", ""), p.get("description", ""))
                        )
                    conn.commit()
                self.send_json({"status": "success"})
            except Exception as exc:
                self.send_error_json(500, str(exc))

        elif path == "/api/settings/test-connection":
            # With the settings typed in the page ("config"), saved or not: one tests first.
            from axiom.backends.failures import text
            try:
                cfg = _config_from_payload(payload)
                error = _narrator(cfg).problem()
                self.send_json({"ok": not error, "error": error, "message": error or text("ai_ready")})
            except Exception as exc:
                self.send_json({"ok": False, "error": str(exc), "message": str(exc)})

        elif path == "/api/models":
            try:
                models = _narrator(_config_from_payload(payload)).list_models()
                self.send_json({"models": list(models or [])})
            except Exception as exc:
                self.send_json({"models": [], "error": str(exc)})

        elif path == "/api/universes/create":
            name = payload.get("name", "New Universe").strip()
            if not name:
                self.send_error_json(400, "Invalid name")
                return
            try:
                safe_name = "".join(c if c.isalnum() or c in "_ " else "_" for c in name)
                universes_dir = get_universes_dir()
                universes_dir.mkdir(parents=True, exist_ok=True)
                db_path = universes_dir / f"{safe_name}.db"
                from axiom.library import universe_name_taken
                if universe_name_taken(universes_dir, safe_name):
                    self.send_error_json(409, f"Universe '{safe_name}' already exists")
                    return
                create_universe_db(str(db_path))
                provision_blank_universe(str(db_path), name)
                if isinstance(payload.get("answers"), dict):
                    from workers.new_world import write_start
                    write_start(str(db_path), payload["answers"])
                self.send_json({"status": "success", "path": str(db_path)})
            except Exception as exc:
                self.send_error_json(500, str(exc))

        elif path == "/api/universes/import":
            axiom_path = payload.get("path", "").strip()
            p_ax = Path(axiom_path) if axiom_path else None
            if not p_ax or not p_ax.is_file():
                self.send_error_json(400, "Archive file does not exist")
                return
            if p_ax.suffix.lower() not in (".axiom", ".zip"):
                self.send_error_json(403, "Universe import requires a .axiom or .zip archive file")
                return
            try:
                from axiom.package import unpack_universe
                universes_dir = get_universes_dir()
                universes_dir.mkdir(parents=True, exist_ok=True)
                dest_folder = unpack_universe(axiom_path, str(universes_dir))
                self.send_json({"status": "success", "path": str(dest_folder)})
            except Exception as exc:
                self.send_error_json(500, str(exc))

        elif path == "/api/universes/import-st":
            from axiom.kernel.loader import is_mod_usable
            cfg = load_config()
            if not is_mod_usable("axiom.sillytavern", cfg):
                self.send_error_json(403, "SillyTavern importer mod (axiom.sillytavern) is disabled or unavailable.")
                return
            st_path = payload.get("path", "").strip()
            p_st = Path(st_path) if st_path else None
            if not p_st or not p_st.is_file():
                self.send_error_json(400, "PNG/JSON card does not exist")
                return
            if p_st.suffix.lower() not in (".png", ".json"):
                self.send_error_json(403, "SillyTavern import requires a .png or .json file")
                return
            try:
                universes_dir = get_universes_dir()
                self.send_json({"status": "success", "path": str(import_st_card(st_path, universes_dir))})
            except Exception as exc:
                self.send_error_json(500, str(exc))

        elif path == "/api/universes/delete":
            uni_path = payload.get("path", "").strip()
            if not uni_path:
                self.send_error_json(400, "Universe path does not exist")
                return
            if not _is_confined_universe_path(uni_path, allow_bundled=False):
                self.send_error_json(403, "Universe path must stay within the user universes directory")
                return
            if not Path(uni_path).exists():
                self.send_error_json(400, "Universe path does not exist")
                return
            try:
                # Mirrors ui/hub_view.py::_on_card_delete_requested: a folder-backed
                # universe's source root must go too (deleting only the compiled
                # .db cache would leave it to be recompiled on the next refresh).
                import shutil
                from axiom import paths
                from axiom.library import universe_root_for
                from axiom.savestore import delete_universe_saves, list_saves

                db_path_str = uni_path
                target = Path(uni_path)
                if target.is_dir():
                    db_path_str = str(target / ".axiom-cache" / "universe.db")

                try:
                    save_ids = [s["save_id"] for s in list_saves(db_path_str)]
                except Exception:
                    save_ids = []
                for sid in save_ids:
                    vector_dir = paths.get_vector_dir() / sid
                    if vector_dir.is_dir():
                        shutil.rmtree(str(vector_dir), ignore_errors=True)
                delete_universe_saves(db_path_str)

                src_root = universe_root_for(db_path_str)
                if src_root is not None:
                    shutil.rmtree(src_root)
                elif target.exists():
                    target.unlink()
                    for suffix in ("-wal", "-shm"):
                        sidecar = Path(uni_path + suffix)
                        if sidecar.exists():
                            sidecar.unlink()

                self.send_json({"status": "success"})
            except Exception as exc:
                self.send_error_json(500, str(exc))

        elif path == "/api/saves/create":
            if self._reject_if_turn_busy():  # it could not be opened: no game left behind
                return
            uni_path = payload.get("universe_path", "")
            player_name = payload.get("player_name", "Alice")
            player_persona = payload.get("player_persona", "")
            difficulty = payload.get("difficulty", "Normal")
            if payload.get("challenge") in ("easy", "normal", "hard"):
                cfg = load_config()
                if cfg.challenge != payload["challenge"]:
                    cfg.challenge = payload["challenge"]
                    save_config(cfg)
            answers = payload.get("setup_answers", {})

            if not uni_path:
                self.send_error_json(400, "Missing universe_path")
                return
            if not _is_confined_universe_path(uni_path, allow_bundled=True):
                self.send_error_json(403, "Universe path must stay within the universes directory")
                return

            try:
                db_path = _ensure_universe_db(uni_path)
                info = create_save(
                    str(db_path),
                    player_name,
                    difficulty,
                    player_persona=player_persona,
                    setup_answers=answers,
                )
                self.send_json({"status": "success", "save_id": info["save_id"], "db_path": info["db_path"]})
            except Exception as exc:
                self.send_error_json(500, str(exc))

        elif path == "/api/saves/delete":
            uni_path = payload.get("universe_path", "")
            save_id = payload.get("save_id", "")
            if not uni_path or not save_id:
                self.send_error_json(400, "Missing parameters")
                return
            if not _is_confined_universe_path(uni_path, allow_bundled=True):
                self.send_error_json(403, "Universe path must stay within the universes directory")
                return
            if "/" in save_id or "\\" in save_id or save_id in (".", "..") or ".." in save_id:
                self.send_error_json(400, "Invalid save_id")
                return
            db_path = Path(uni_path)
            if db_path.is_dir():
                db_path = db_path / ".axiom-cache" / "universe.db"
            try:
                from axiom.savestore import delete_save
                deleted = delete_save(str(db_path), save_id)
                if deleted:
                    import shutil
                    from axiom import paths
                    vec_root = paths.get_vector_dir().resolve()
                    vector_dir = (vec_root / save_id).resolve()
                    if vector_dir.is_relative_to(vec_root) and vector_dir != vec_root and vector_dir.exists():
                        shutil.rmtree(str(vector_dir))
                    self.send_json({"status": "success"})
                else:
                    self.send_error_json(404, "Save not found")
            except Exception as exc:
                self.send_error_json(500, str(exc))

        elif path == "/api/saves/fork":
            uni_path = payload.get("universe_path", "")
            save_id = payload.get("save_id", "")
            turn_id = payload.get("turn_id", 0)
            name = payload.get("name", "Timeline B")
            if not uni_path or not save_id:
                self.send_error_json(400, "Missing parameters")
                return
            if not _is_confined_universe_path(uni_path, allow_bundled=True):
                self.send_error_json(403, "Universe path must stay within the universes directory")
                return
            db_path = Path(uni_path)
            if db_path.is_dir():
                db_path = db_path / ".axiom-cache" / "universe.db"
            try:
                # Delegate to the engine's fork_save (axiom/saves.py) rather than
                # hand-rolling the copy here: it also carries over Active_Modifiers,
                # Fired_Scheduled_Events (with fired_turn_id), Timeline and
                # Items_Inventory, and rebuilds/snapshots the state cache
                # (TICKET-034/075/086 fixes this reimplementation was missing).
                from axiom.savestore import fork_save_separated
                play_db = resolve_save_db(str(db_path), save_id) or str(db_path)  # module-level import
                fork_info = fork_save_separated(play_db, save_id, at_turn=int(turn_id), player_name=name)
                new_save_id = fork_info["save_id"]

                self.send_json({"status": "success", "new_save_id": new_save_id})
            except Exception as exc:
                self.send_error_json(500, str(exc))

        elif path == "/api/saves/edit":
            uni_path = payload.get("universe_path", "")
            save_id = payload.get("save_id", "")
            original_toml = payload.get("original_toml", "")
            edited_toml = payload.get("edited_toml", "")

            if not uni_path or not save_id:
                self.send_error_json(400, "Missing parameters")
                return
            if not _is_confined_universe_path(uni_path, allow_bundled=True):
                self.send_error_json(403, "Universe path must stay within the universes directory")
                return

            db_path = Path(uni_path)
            if db_path.is_dir():
                db_path = db_path / ".axiom-cache" / "universe.db"

            try:
                import tomllib
                from axiom.saves import SaveError, apply_correction, diff_save_states

                before = tomllib.loads(original_toml)
                after = tomllib.loads(edited_toml)

                patch = diff_save_states(before, after)
                if not any(patch.values()):
                    self.send_json({"status": "no_change", "turn": -1})
                    return

                db = resolve_save_db(str(db_path), save_id) or str(db_path)
                turn = apply_correction(db, save_id, patch)
                
                from axiom.events import EventSourcer
                sourcer = EventSourcer(db)
                sourcer.rebuild_state_cache(save_id)

                self.send_json({"status": "success", "turn": turn})
            except NotANumberError as exc:
                said = tr("save_edit_not_number", stat=exc.stat, value=exc.value)
                self.send_error_json(400, f"{said}\n\n({exc})")
            except Exception as exc:
                self.send_error_json(500, str(exc))

        elif path == "/api/saves/state":
            uni_path = payload.get("universe_path") or payload.get("universe") or ""
            save_id = payload.get("save_id") or ""
            db_hint = payload.get("db_path") or payload.get("db") or ""
            if not save_id:
                self.send_error_json(400, "Missing save_id")
                return
            if uni_path and not _is_confined_universe_path(uni_path, allow_bundled=True):
                self.send_error_json(403, "Universe path must stay within the universes directory")
                return
            db_path = Path(uni_path) if uni_path else None
            if db_path and db_path.is_dir():
                db_path = db_path / ".axiom-cache" / "universe.db"
            try:
                from axiom.saves import apply_structured_state
                db = None
                if db_hint:
                    if not _is_confined_save_db_path(db_hint):
                        self.send_error_json(403, "Save database path is outside allowed AxiomAI directories")
                        return
                    if Path(db_hint).is_file():
                        db = db_hint
                if not db and db_path:
                    db = resolve_save_db(str(db_path), save_id)
                if not db:
                    db = find_save_db(save_id)
                if not db:
                    self.send_error_json(404, f"Save not found: {save_id}")
                    return
                turn = apply_structured_state(db, save_id, payload)
                self.send_json({"status": "success", "turn": turn})
            except NotANumberError as exc:
                said = tr("save_edit_not_number", stat=exc.stat, value=exc.value)
                self.send_error_json(400, f"{said}\n\n({exc})")
            except Exception as exc:
                self.send_error_json(500, str(exc))

        elif path == "/api/session/changes":
            # Count a change of the last turn, or not: the AI sometimes counts what did not happen.
            if not self._require_active_session() or self._reject_if_turn_busy():
                return
            from axiom.turn_changes import ChangeError
            try:
                with ACTIVE_SESSION_LOCK:
                    ACTIVE_SESSION.set_change_counted(int(payload.get("id") or 0), bool(payload.get("counted")))
                    snapshot = build_session_snapshot()
                self.send_json(snapshot)
            except ChangeError as exc:
                self.send_json({"error": exc.code, "code": exc.code}, status=409)
            except Exception as exc:
                self.send_error_json(500, str(exc))

        elif path == "/api/help/done":
            from axiom.kernel.registry import get_active_registry
            service = get_active_registry().get_service("help_system")
            if service is not None:
                service.mark_done(str(payload.get("name", "")))
            self.send_json({"status": "success"})

        elif path == "/api/options":
            # `chosen` is what the page has not saved yet; "save" writes it.
            service = _options_service()
            action, args = payload.get("action"), payload.get("args") or []
            if service is None or action not in ("set_profile", "set_value", "save_profile", "delete_profile", "save"):
                self.send_error_json(400, "Unknown action")
                return
            cfg = load_config()
            cfg.mod_settings[_OPTIONS_MOD] = {**(cfg.mod_settings.get(_OPTIONS_MOD) or {}), **(payload.get("chosen") or {})}
            try:
                if action == "save":
                    save_config(cfg)
                    from axiom.kernel.loader import get_kernel_registry
                    get_kernel_registry().load_state.refresh_settings(cfg)
                else:
                    getattr(service, action)(*args, config=cfg)
                self.send_json(_options_table(service, cfg))
            except (TypeError, ValueError) as exc:
                self.send_error_json(400, str(exc))

        elif path == "/api/session/inventory/move":
            if not ACTIVE_SESSION:
                self.send_error_json(400, "No active session loaded")
                return
            if self._reject_if_turn_busy():
                return
            instance_id = payload.get("instance_id")
            dest_kind = payload.get("dest_kind") or payload.get("dest_holder_kind")
            dest_id = payload.get("dest_id") or payload.get("dest_holder_id")
            if not instance_id or not dest_kind or not dest_id:
                self.send_error_json(400, "Missing required parameters")
                return
            try:
                with ACTIVE_SESSION_LOCK:
                    inv_service = ACTIVE_SESSION.kernel_registry.get_service("inventory") if getattr(ACTIVE_SESSION, "kernel_registry", None) else None
                    # Inventory rules belong to the axiom.inventory mod: no game write
                    # from the UI when it is not loaded.
                    if not (inv_service and hasattr(inv_service, "move")):
                        self.send_error_json(409, "Inventory mod (axiom.inventory) is not loaded")
                        return
                    inv_service.move(
                        ACTIVE_SESSION._db_path, ACTIVE_SESSION._save_id, instance_id, dest_kind, dest_id,
                        quantity=payload.get("quantity") or 1,
                    )
                self.send_json({"status": "ok"})
            except Exception as exc:
                self.send_error_json(500, str(exc))


        elif path == "/api/session/start":
            if self._reject_if_turn_busy():
                return
            uni_path = payload.get("universe_path", "")
            save_id = payload.get("save_id", "")
            difficulty = payload.get("difficulty", "Normal")
            if not uni_path or not save_id:
                self.send_error_json(400, "Missing parameters")
                return
            if not _is_confined_universe_path(uni_path, allow_bundled=True):
                self.send_error_json(403, "Universe path must stay within the universes directory")
                return

            try:
                db_path = _ensure_universe_db(uni_path)
                # Resolve separate save DBs (and resync definition if the
                # universe source changed) — same as Qt's prepare_save_for_play.
                play_db = prepare_save_for_play(str(db_path), save_id)
                if not play_db:
                    self.send_error_json(404, f"Save not found: {save_id}")
                    return

                cfg = load_config()
                from axiom.session import resolve_llm_backend
                llm = resolve_llm_backend(cfg)
                
                # Check for companion mode models
                hero_llm = None
                if difficulty == "Companion":
                    from axiom.config import resolve_extraction_model
                    hero_llm = resolve_llm_backend(cfg, model_override=resolve_extraction_model(cfg))

                with ACTIVE_SESSION_LOCK:
                    ACTIVE_SESSION = Session(
                        play_db,
                        save_id,
                        llm=llm,
                        mode=difficulty,
                        hero_llm=hero_llm
                    )
                reset_living_memory_buffer()
                # If this save is already several turns past the last fact
                # extraction (common after a server restart), the engine kicks a
                # catch-up job (no-op without the axiom.living_memory mod).
                try:
                    ACTIVE_SESSION.start_living_memory_catchup()
                except Exception:
                    logger.exception("Living-memory session catch-up failed to start")

                snapshot = ACTIVE_SESSION.get_state_snapshot()
                from axiom.session import get_auto_canonize
                snapshot["auto_canonize"] = get_auto_canonize(cfg)
                snapshot["modpack_warning"] = ACTIVE_SESSION.modpack_warning
                snapshot["recommended_mods_warning"] = ACTIVE_SESSION.recommended_mods_warning
                self.send_json(snapshot)
            except Exception as exc:
                from axiom.backends.base import GenerationCancelled
                if isinstance(exc, GenerationCancelled):
                    self.send_error_json(409, str(exc))
                else:
                    self.send_error_json(500, str(exc))

        elif path == "/api/mods/action":
            if self._reject_if_turn_busy():
                return
            web = _web_ui_service()
            if web is None or not ACTIVE_SESSION:
                self.send_error_json(400, "No active session or web UI mod")
                return
            try:
                with ACTIVE_SESSION_LOCK:
                    message = web.run_action(str(payload.get("id", "")), ACTIVE_SESSION)
                self.send_json({"status": "success", "message": message})
            except KeyError:
                self.send_error_json(404, "Unknown mod action")
            except Exception as exc:
                self.send_error_json(500, str(exc))

        elif path == "/api/mods/web-settings":
            web = _web_ui_service()
            if web is None:
                self.send_error_json(400, "Web UI mod not loaded")
                return
            try:
                cfg = load_config()
                web.save_settings(str(payload.get("id", "")), dict(payload.get("values") or {}), cfg)
                save_config(cfg)
                from axiom.kernel.loader import get_kernel_registry
                get_kernel_registry().load_state.refresh_settings(cfg)
                self.send_json({"status": "success"})
            except KeyError:
                self.send_error_json(404, "Unknown settings tab")
            except (TypeError, ValueError) as exc:
                self.send_error_json(400, str(exc))

        elif path == "/api/session/auto-canonize":
            try:
                enabled = bool(payload.get("enabled", False))
                from axiom.session import set_auto_canonize
                cfg = load_config()
                set_auto_canonize(cfg, enabled)
                save_config(cfg)
                self.send_json({"status": "success", "auto_canonize": enabled})
            except Exception as exc:
                self.send_error_json(500, str(exc))

        elif path == "/api/session/turn":
            player_input = payload.get("player_input", "").strip()
            intents = payload.get("intents", None)
            snapshot, err_status, err_msg = execute_session_turn(
                player_input=player_input, intents=intents, travel_to=payload.get("travel_to") or None
            )
            if err_status:
                self.send_error_json(err_status, err_msg)
                return
            self.send_json(snapshot)

        elif path == "/api/session/turn/stream":
            player_input = payload.get("player_input", "").strip()
            intents = payload.get("intents", None)
            self._stream_session_turn(
                player_input=player_input, intents=intents, travel_to=payload.get("travel_to") or None)

        elif path == "/api/session/cancel":
            n = request_turn_cancel()
            self.send_json({"cancelled": n > 0, "count": n})

        elif path == "/api/session/verbosity":
            if not ACTIVE_SESSION:
                self.send_error_json(400, "No active session loaded")
                return
            level = (payload.get("level") or "").strip().lower()
            if level not in ("short", "balanced", "talkative"):
                self.send_error_json(400, "level must be short, balanced, or talkative")
                return
            try:
                with get_connection(ACTIVE_SESSION._db_path) as conn:
                    conn.execute(
                        "INSERT OR REPLACE INTO Universe_Meta (key, value) VALUES ('llm_verbosity', ?);",
                        (level,),
                    )
                    conn.commit()
                self.send_json({"status": "success", "level": level})
            except Exception as exc:
                self.send_error_json(500, str(exc))

        elif path == "/api/universe/params":
            uni_path = payload.get("universe_path") or payload.get("universe")
            if uni_path and not _is_confined_universe_path(uni_path, allow_bundled=False):
                self.send_error_json(403, "Universe path must stay within the user universes directory")
                return
            db_path = _resolve_universe_db_path(uni_path)
            if not db_path:
                self.send_error_json(400, "Missing universe (and no active session)")
                return
            try:
                cfg = load_config()
                params = {k: float(payload[k]) for k in ("llm_temperature", "llm_top_p") if payload.get(k) is not None}
                targets = [db_path]
                if ACTIVE_SESSION is not None and _plays_universe(ACTIVE_SESSION._db_path, db_path):
                    targets.append(ACTIVE_SESSION._db_path)  # a game keeps its own copy
                for target in targets:
                    with get_connection(target) as conn:
                        stored = {r["key"] for r in conn.execute("SELECT key FROM Universe_Meta;")}
                        for key, value in params.items():
                            # The form sends the general settings back when the universe has
                            # none: that is not a choice for this universe.
                            if key in stored or value != getattr(cfg, key):
                                conn.execute(
                                    "INSERT OR REPLACE INTO Universe_Meta (key, value) VALUES (?, ?);",
                                    (key, str(value)),
                                )
                        conn.commit()
                from axiom.library import sync_source_from_db, universe_root_for
                if universe_root_for(db_path):
                    sync_source_from_db(db_path, universe_root_for(db_path))
                self.send_json({"status": "success"})
            except Exception as exc:
                self.send_error_json(500, str(exc))

        elif path == "/api/session/canonize":
            if not ACTIVE_SESSION:
                self.send_error_json(400, "No active session loaded")
                return
            if self._reject_if_turn_busy():
                return
            preview = payload.get("preview", True)
            text = (payload.get("text") or "").strip()
            if not text:
                text = recent_narrative_text()
            if not text:
                self.send_error_json(400, "No narrative to canonize")
                return
            llm = None
            prev_cancel = None
            try:
                from axiom.canonize import canonize_story
                from axiom.backends.base import GenerationCancelled
                from axiom.config import resolve_extraction_model
                from axiom.session import resolve_llm_backend
                cfg_canon = load_config()
                try:
                    llm = resolve_llm_backend(cfg_canon, model_override=resolve_extraction_model(cfg_canon))
                except Exception:
                    llm = getattr(ACTIVE_SESSION, "_llm", None)
                if llm is not None:
                    prev_cancel = getattr(llm, "cancel_event", None)
                    llm.cancel_event = TURN_CANCEL
                    TURN_CANCEL.clear()
                with ACTIVE_SESSION_LOCK:
                    info = canonize_story(
                        ACTIVE_SESSION._db_path,
                        text,
                        preview=bool(preview),
                        llm=llm,
                        origin_turn=int(getattr(ACTIVE_SESSION, "_turn_id", 0) or 0),
                        save_id=ACTIVE_SESSION._save_id,
                    )
                with LAST_CANONIZE_LOCK:
                    LAST_CANONIZE_PREVIEW.clear()
                    if info.get("staged_dir"):
                        LAST_CANONIZE_PREVIEW.update(
                            staged_dir=info.get("staged_dir"),
                            src_dir=info.get("src_dir") or "",
                            universe_db=info.get("universe_db") or "",
                            save_db=ACTIVE_SESSION._db_path,
                        )
                diffs = info.get("diffs") or []
                diff_text = "\n\n".join(
                    d.get("diff", "") if isinstance(d, dict) else str(d) for d in diffs
                )
                self.send_json({
                    "applied": bool(info.get("applied")),
                    "diffs": diffs,
                    "diff": diff_text,
                    "staged_dir": info.get("staged_dir") or "",
                    "src_dir": info.get("src_dir") or "",
                    "universe_db": info.get("universe_db") or "",
                    "counts": info.get("counts") or {},
                    "entities": info.get("entities") or [],
                    "lore_entries": info.get("lore_entries") or [],
                    "scope": info.get("scope") or "save",
                })
            except GenerationCancelled as exc:
                self.send_error_json(409, str(exc))
            except ValueError as exc:
                self.send_error_json(422, str(exc))
            except Exception as exc:
                self.send_error_json(500, str(exc))
            finally:
                if llm is not None:
                    llm.cancel_event = prev_cancel

        elif path == "/api/session/canonize/apply":
            if not ACTIVE_SESSION:
                self.send_error_json(400, "No active session loaded")
                return
            if self._reject_if_turn_busy():
                return
            lore = payload.get("lore_entries")
            entities = payload.get("entities")
            scope = (payload.get("scope") or "save").strip().lower()
            if lore is not None or entities is not None:
                try:
                    from axiom.canonize import apply_canonize_selection, _resolve_universe_db
                    universe_db = ""
                    if scope == "world":
                        universe_db = _resolve_universe_db(ACTIVE_SESSION._db_path)
                    counts = apply_canonize_selection(
                        save_db=ACTIVE_SESSION._db_path,
                        universe_db=universe_db,
                        entities=entities or [],
                        lore=lore or [],
                        scope=scope,
                        origin_turn=int(getattr(ACTIVE_SESSION, "_turn_id", 0) or 0),
                        save_id=ACTIVE_SESSION._save_id,
                    )
                    self.send_json({"status": "success", "applied": True, "counts": counts, "scope": counts.get("scope", scope)})
                except ValueError as exc:
                    self.send_error_json(422, str(exc))
                except Exception as exc:
                    self.send_error_json(500, str(exc))
                return
            # Paths come ONLY from the server-side preview of this session;
            # any staged_dir/src_dir/universe_db in the payload is ignored.
            with LAST_CANONIZE_LOCK:
                staged = dict(LAST_CANONIZE_PREVIEW)
            staged_dir = staged.get("staged_dir") or ""
            src_dir = staged.get("src_dir") or ""
            universe_db = staged.get("universe_db") or ""
            if (not staged_dir or not src_dir or not universe_db
                    or staged.get("save_db") != ACTIVE_SESSION._db_path):
                self.send_error_json(400, "Missing selection or no pending canonize preview")
                return
            try:
                from axiom.canonize import apply_canonize_preview
                with LAST_CANONIZE_LOCK:
                    LAST_CANONIZE_PREVIEW.clear()
                apply_canonize_preview(
                    staged_dir, src_dir, universe_db, save_db=ACTIVE_SESSION._db_path
                )
                self.send_json({"status": "success", "applied": True, "scope": "world"})
            except Exception as exc:
                self.send_error_json(500, str(exc))

        elif path == "/api/session/hardcore-delete":
            try:
                with ACTIVE_SESSION_LOCK:
                    if not ACTIVE_SESSION:
                        self.send_error_json(400, "No active session loaded")
                        return
                    db_path = ACTIVE_SESSION._db_path
                    save_id = ACTIVE_SESSION._save_id
                    if ACTIVE_SESSION._mode != "Hardcore":
                        self.send_error_json(400, "Active session is not in Hardcore mode")
                        return
                    ACTIVE_SESSION = None  # drop engine references before deleting

                    deleted = perform_hardcore_deletion(db_path, save_id)
                if deleted:
                    self.send_json({"status": "success"})
                else:
                    self.send_error_json(500, "Deletion failed: save not found")
            except Exception as exc:
                self.send_error_json(500, str(exc))

        elif path == "/api/session/rewind":
            target_turn = payload.get("target_turn_id")
            if not isinstance(target_turn, int) or isinstance(target_turn, bool) or target_turn < 0:
                self.send_error_json(400, "'target_turn_id' must be a turn number")
                return
            try:
                with ACTIVE_SESSION_LOCK:
                    if not ACTIVE_SESSION:
                        self.send_error_json(400, "No active session loaded")
                        return
                    summary = ACTIVE_SESSION.rewind(target_turn)
                    snap = ACTIVE_SESSION.get_state_snapshot(include_history=True)
                    snap["backup_failed"] = bool(summary.get("backup_failed"))
                self.send_json(snap)
            except Exception as exc:
                self.send_error_json(500, str(exc))

        elif path == "/api/session/variant":
            if not ACTIVE_SESSION:
                self.send_error_json(400, "No active session loaded")
                return
            turn_id = payload.get("turn_id")
            variant_index = payload.get("variant_index")
            if turn_id is None or variant_index is None:
                self.send_error_json(400, "Missing parameters")
                return
            try:
                with ACTIVE_SESSION_LOCK:
                    with get_connection(ACTIVE_SESSION._db_path) as conn:
                        row = conn.execute(
                            "SELECT payload FROM Event_Log WHERE save_id=? AND turn_id=? AND event_type='narrative_text';",
                            (ACTIVE_SESSION._save_id, turn_id)
                        ).fetchone()
                    if not row:
                        self.send_error_json(404, "Narrative event not found for this turn")
                        return

                    variant_payload = json.loads(row["payload"])
                    if not isinstance(variant_payload, dict) or "variants" not in variant_payload:
                        text = variant_payload.get("text", "") if isinstance(variant_payload, dict) else str(variant_payload)
                        variant_payload = {"active": 0, "variants": [text]}
                    if not (0 <= variant_index < len(variant_payload["variants"])):
                        self.send_error_json(400, "Variant index out of range")
                        return
                    variant_payload["active"] = variant_index

                    from axiom.events import EventSourcer
                    EventSourcer(ACTIVE_SESSION._db_path).update_event_payload(
                        ACTIVE_SESSION._save_id, turn_id, "narrative_text", variant_payload
                    )

                self.send_json(build_session_snapshot())
            except Exception as exc:
                from axiom.backends.base import GenerationCancelled
                if isinstance(exc, GenerationCancelled):
                    self.send_error_json(409, str(exc))
                else:
                    self.send_error_json(500, str(exc))

        elif path == "/api/session/regenerate":
            if not ACTIVE_SESSION:
                self.send_error_json(400, "No active session loaded")
                return
            raw_turn_id = payload.get("turn_id")
            if raw_turn_id is None:
                self.send_error_json(400, "Missing turn_id")
                return
            try:
                turn_id = int(raw_turn_id)
            except (TypeError, ValueError):
                self.send_error_json(400, "Invalid turn_id")
                return
            if turn_id <= 0:
                self.send_error_json(400, "turn_id must be >= 1")
                return
            with TURN_BUSY_LOCK:
                if TURN_BUSY:
                    self.send_error_json(409, "A turn is already in progress")
                    return
                TURN_BUSY = True
            TURN_CANCEL.clear()
            llm = getattr(ACTIVE_SESSION, "_llm", None)
            try:
                if llm is not None:
                    llm.cancel_event = TURN_CANCEL
                with ACTIVE_SESSION_LOCK:
                    from axiom.events import EventSourcer
                    events = EventSourcer(ACTIVE_SESSION._db_path)

                    turn_events = events.get_events(
                        ACTIVE_SESSION._save_id, start_turn_id=turn_id - 1, up_to_turn_id=turn_id
                    )
                    user_message = ""
                    for ev in turn_events:
                        if ev["turn_id"] == turn_id and ev["event_type"] in ("user_input", "hero_intent"):
                            p = ev["payload"]
                            user_message = p.get("text", "") if isinstance(p, dict) else str(p)
                            break
                    if not user_message:
                        user_message = "..."

                    # -1 (not 0) so turn 0's genesis events are included, mirroring
                    # Session._load_history's early-game handling.
                    sub_history = events.get_events(
                        ACTIVE_SESSION._save_id, start_turn_id=-1, up_to_turn_id=turn_id - 1
                    )

                    with get_connection(ACTIVE_SESSION._db_path) as conn:
                        meta_row = conn.execute(
                            "SELECT key, value FROM Universe_Meta WHERE key IN ('llm_temperature', 'llm_top_p');"
                        ).fetchall()
                    meta = {r["key"]: r["value"] for r in meta_row}
                    try:
                        temperature = float(meta.get("llm_temperature", "0.7")) + 0.1
                    except ValueError:
                        temperature = 0.8
                    try:
                        top_p = float(meta.get("llm_top_p", "1.0"))
                    except ValueError:
                        top_p = 1.0

                    ACTIVE_SESSION.regenerate_variant(
                        turn_id, sub_history, user_message,
                        temperature=temperature, top_p=top_p,
                        verbosity_level=resolve_session_verbosity(),
                    )

                self.send_json(build_session_snapshot())
            except Exception as exc:
                from axiom.backends.base import GenerationCancelled
                if isinstance(exc, GenerationCancelled):
                    self.send_error_json(409, str(exc))
                else:
                    self.send_error_json(500, str(exc))
            finally:
                TURN_CANCEL.clear()
                if llm is not None:
                    llm.cancel_event = None
                with TURN_BUSY_LOCK:
                    TURN_BUSY = False

        elif path == "/api/session/edit-message":
            if not ACTIVE_SESSION:
                self.send_error_json(400, "No active session loaded")
                return
            event_type = payload.get("event_type", "")
            raw_turn_id = payload.get("turn_id")
            new_text = (payload.get("new_text") or "").strip()
            if raw_turn_id is None or not new_text or event_type not in ("user_input", "hero_intent", "narrative_text"):
                self.send_error_json(400, "Missing/invalid parameters")
                return
            try:
                turn_id = int(raw_turn_id)
            except (TypeError, ValueError):
                self.send_error_json(400, "Invalid turn_id")
                return
            if (event_type == "narrative_text" and turn_id < 0) or (event_type != "narrative_text" and turn_id <= 0):
                self.send_error_json(
                    400,
                    "turn_id must be >= 0 for narrative_text and >= 1 for user/hero messages",
                )
                return
            with TURN_BUSY_LOCK:
                if TURN_BUSY:
                    self.send_error_json(409, "A turn is already in progress")
                    return
                TURN_BUSY = True
            TURN_CANCEL.clear()
            llm = getattr(ACTIVE_SESSION, "_llm", None)
            try:
                if llm is not None:
                    llm.cancel_event = TURN_CANCEL
                with ACTIVE_SESSION_LOCK:
                    if event_type == "user_input":
                        # Rewind to just before this turn, then resubmit the corrected
                        # text as a new turn -- mirrors
                        # ui/tabletop_view.py::_on_edit_message_requested.
                        res = ACTIVE_SESSION.replace_player_message(
                            turn_id, new_text,
                            player_id=resolve_player_entity_id(ACTIVE_SESSION),
                            verbosity_level=resolve_session_verbosity(),
                        )
                        snapshot = ACTIVE_SESSION.get_state_snapshot(include_history=True, last_result=res)
                    elif event_type == "hero_intent":
                        from axiom.events import EventSourcer
                        events = EventSourcer(ACTIVE_SESSION._db_path)
                        events.update_event_payload(
                            ACTIVE_SESSION._save_id, turn_id, "hero_intent", {"text": new_text}
                        )
                        snapshot = build_session_snapshot()
                    else:
                        from axiom.events import EventSourcer
                        events = EventSourcer(ACTIVE_SESSION._db_path)
                        with get_connection(ACTIVE_SESSION._db_path) as conn:
                            row = conn.execute(
                                "SELECT payload FROM Event_Log WHERE save_id=? AND turn_id=? AND event_type='narrative_text';",
                                (ACTIVE_SESSION._save_id, turn_id)
                            ).fetchone()
                        if not row:
                            self.send_error_json(404, "Narrative event not found for this turn")
                            return

                        edited_payload = json.loads(row["payload"])
                        if isinstance(edited_payload, dict) and "variants" in edited_payload and "active" in edited_payload:
                            variants = list(edited_payload["variants"])
                            active = edited_payload["active"]
                            if 0 <= active < len(variants):
                                variants[active] = new_text
                                edited_payload["variants"] = variants
                            else:
                                edited_payload["text"] = new_text
                        elif isinstance(edited_payload, dict):
                            edited_payload["text"] = new_text
                        else:
                            edited_payload = {"text": new_text}

                        events.update_event_payload(ACTIVE_SESSION._save_id, turn_id, "narrative_text", edited_payload)

                        snapshot = build_session_snapshot()

                self.send_json(snapshot)
            except Exception as exc:
                from axiom.backends.base import GenerationCancelled
                if isinstance(exc, GenerationCancelled):
                    self.send_error_json(409, str(exc))
                else:
                    self.send_error_json(500, str(exc))
            finally:
                TURN_CANCEL.clear()
                if llm is not None:
                    llm.cancel_event = None
                with TURN_BUSY_LOCK:
                    TURN_BUSY = False

        elif path == "/api/session/illustrate":
            if not ACTIVE_SESSION:
                self.send_error_json(400, "No active session loaded")
                return
            from axiom.kernel.loader import is_mod_usable
            cfg = load_config()
            if not is_mod_usable("axiom.illustrations", cfg):
                self.send_error_json(409, "Illustrations mod (axiom.illustrations) is disabled or unavailable.")
                return
            reg = getattr(ACTIVE_SESSION, "kernel_registry", None)
            illus_svc = reg.get_service("illustrations") if reg is not None else None
            if illus_svc is None:
                self.send_error_json(409, "Illustrations service is not loaded.")
                return
            try:
                req_turn = payload.get("turn_id")
                narrative = (payload.get("narrative") or "").strip()
                target_turn_id = int(req_turn) if req_turn is not None else int(getattr(ACTIVE_SESSION, "_turn_id", 0) or 0)
                if not narrative:
                    with get_connection(ACTIVE_SESSION._db_path) as conn:
                        if req_turn is not None:
                            row = conn.execute(
                                "SELECT turn_id, payload FROM Event_Log "
                                "WHERE save_id = ? AND turn_id = ? AND event_type = 'narrative_text' "
                                "ORDER BY event_id DESC LIMIT 1;",
                                (ACTIVE_SESSION._save_id, target_turn_id),
                            ).fetchone()
                        else:
                            row = conn.execute(
                                "SELECT turn_id, payload FROM Event_Log "
                                "WHERE save_id = ? AND event_type = 'narrative_text' "
                                "ORDER BY event_id DESC LIMIT 1;",
                                (ACTIVE_SESSION._save_id,),
                            ).fetchone()
                    if row:
                        target_turn_id = int(row["turn_id"])
                        p = json.loads(row["payload"])
                        if isinstance(p, dict) and isinstance(p.get("variants"), list) and p["variants"]:
                            idx = min(int(p.get("active") or 0), len(p["variants"]) - 1)
                            narrative = str(p["variants"][idx] or "").strip()
                        elif isinstance(p, dict):
                            narrative = str(p.get("text") or "").strip()
                        else:
                            narrative = str(p or "").strip()
                if not narrative:
                    self.send_error_json(400, tr("no_narrative_to_illustrate", default="No scene to illustrate."))
                    return
                from axiom import paths as axiom_paths
                illus_svc.remember_root(ACTIVE_SESSION._save_id, axiom_paths._data_root())
                img_path = illus_svc.generate_turn_image(
                    save_id=ACTIVE_SESSION._save_id,
                    turn_id=target_turn_id,
                    narrative_text=narrative,
                    cfg=cfg,
                    llm=getattr(ACTIVE_SESSION, "_llm", None),
                    force=True,
                )
                if not img_path:
                    self.send_error_json(502, illus_svc.last_error or "Image generation returned no image (check backend settings).")
                    return
                self.send_json({
                    "status": "success",
                    "turn_id": target_turn_id,
                    "image_path": Path(img_path).name,
                    "url": f"/assets/{ACTIVE_SESSION._save_id}/{Path(img_path).name}",
                })
            except Exception as exc:
                self.send_error_json(500, str(exc))

        elif path == "/api/session/memory/fact":
            self._handle_memory_fact_mutation(payload)
        elif path == "/api/session/memory/belief":
            self._handle_memory_belief_mutation(payload)
        elif path == "/api/session/memory/model":
            self._handle_memory_model_mutation(payload)
        elif path == "/api/session/memory/extract":
            # Manual "extract now" / catch-up from Event_Log since last facts.
            if not ACTIVE_SESSION:
                self.send_error_json(400, "No active session loaded")
                return
            if self._reject_if_turn_busy():
                return
            try:
                result = run_living_memory_extract_now(force_catchup=True)
                self.send_json(result)
            except Exception as exc:
                self.send_error_json(500, str(exc))

        elif path == "/api/creator/infer-stats":
            # Classify which stats are temporary and on what basis.
            # Does not persist — Creator applies the returned parameters, then Save.
            stats = payload.get("stats") or []
            hint = str(payload.get("world_hint") or "")
            try:
                from axiom.config import resolve_extraction_model
                from axiom.kernel.loader import get_kernel_registry
                from axiom.session import resolve_llm_backend
                stats_svc = get_kernel_registry().get_service("stat_dynamics")
                if stats_svc is None:
                    self.send_error_json(409, "Temporary stats need the core.stat_dynamics mod.")
                    return
                cfg = load_config()
                llm = resolve_llm_backend(cfg, model_override=resolve_extraction_model(cfg))
                self.send_json({"stats": stats_svc.infer(stats, llm, world_hint=hint)})
            except Exception as exc:
                self.send_error_json(500, str(exc))

        elif path == "/api/creator/save":
            uni_path = query_params_from_url(self.path).get("universe", "")
            if not uni_path:
                self.send_error_json(400, "Missing 'universe' parameter")
                return
            if not _is_confined_universe_path(uni_path, allow_bundled=False):
                self.send_error_json(403, "Universe path must stay within the user universes directory")
                return

            # Each list replaces the stored one: a missing list is a bug of the caller, not "empty".
            missing = [
                k for k in ("entities", "stats", "rules", "lore", "locations", "connections", "events", "setup_questions")
                if not isinstance(payload.get(k), list)
            ]
            if missing:
                self.send_error_json(400, f"Missing lists: {', '.join(missing)}")
                return

            db_path = Path(uni_path)
            is_folder = db_path.is_dir()
            if is_folder:
                db_path = db_path / ".axiom-cache" / "universe.db"

            try:
                from axiom.schema import ENTITY_ROLES, ensure_entity_type, migrate_schema
                migrate_schema(str(db_path))
                _populate_preview_path(uni_path).unlink(missing_ok=True)
                # Write changes back to SQLite database
                with get_connection(str(db_path)) as conn:
                    # Sync metadata
                    meta = payload.get("metadata", {})
                    for k, v in meta.items():
                        conn.execute("INSERT OR REPLACE INTO Universe_Meta (key, value) VALUES (?, ?);", (k, str(v)))
                        
                    # Sync Calendar
                    cal = payload.get("calendar", {})
                    if cal:
                        from axiom.universe_format import calendar_from_meta, calendar_to_meta
                        row = conn.execute(
                            "SELECT value FROM Universe_Meta WHERE key = 'calendar_config';"
                        ).fetchone()
                        merged = {**calendar_from_meta(row[0] if row else None), **cal}
                        months = merged["month_names"]
                        if "days_per_month" not in cal or len(merged["days_per_month"]) != len(months):
                            # The editor does not send month lengths: keep the stored ones
                            # (30 days for an added month) instead of resetting them all.
                            kept = list(merged["days_per_month"])[: len(months)]
                            merged["days_per_month"] = kept + [30] * (len(months) - len(kept))
                        conn.execute(
                            "INSERT OR REPLACE INTO Universe_Meta (key, value) VALUES ('calendar_config', ?);",
                            (calendar_to_meta(merged),),
                        )
                        
                    # Sync types then stats (FK order)
                    for t in payload.get("entity_types") or []:
                        tid = str(t.get("type_id") or "").strip()
                        if not tid:
                            continue
                        role = str(t.get("role") or "npc").strip().lower()
                        if role not in ENTITY_ROLES:
                            role = "npc"
                        ensure_entity_type(
                            conn, tid,
                            name=str(t.get("name") or tid),
                            role=role,
                            description=str(t.get("description") or ""),
                            is_builtin=1 if t.get("is_builtin") else 0,
                        )

                    conn.execute("DELETE FROM Stat_Type_Links;")
                    conn.execute("DELETE FROM Stat_Definitions;")
                    from axiom.universe_format import fold_stat_parameters as fold_into_parameters
                    for s in payload.get("stats", []):
                        params = fold_into_parameters(s)
                        conn.execute("INSERT INTO Stat_Definitions (stat_id, name, value_type, description, parameters) VALUES (?, ?, ?, ?, ?);",
                                     (s["stat_id"], s["name"], s["value_type"], s["description"], json.dumps(params)))
                        for tid in s.get("applies_to") or []:
                            ensure_entity_type(conn, str(tid))
                            conn.execute(
                                "INSERT OR IGNORE INTO Stat_Type_Links (stat_id, type_id) VALUES (?, ?);",
                                (s["stat_id"], str(tid)),
                            )
                        
                    # Sync Entities
                    conn.execute("DELETE FROM Entities;")
                    conn.execute("DELETE FROM Entity_Stats;")
                    for ent in payload.get("entities", []):
                        ensure_entity_type(conn, ent.get("entity_type") or "npc")
                        is_active = 1 if ent.get("is_active", True) else 0
                        conn.execute(
                            "INSERT INTO Entities (entity_id, entity_type, name, description, is_active) VALUES (?, ?, ?, ?, ?);",
                            (ent["entity_id"], ent["entity_type"], ent["name"], ent["description"], is_active),
                        )
                        for sk, sv in ent.get("stats", {}).items():
                            conn.execute("INSERT INTO Entity_Stats (entity_id, stat_key, stat_value) VALUES (?, ?, ?);",
                                         (ent["entity_id"], sk, str(sv)))
                            
                    # Sync Map
                    from axiom.db_helpers import replace_map
                    replace_map(conn, payload.get("locations") or [], payload.get("connections") or [])

                    # Sync Rules
                    conn.execute("DELETE FROM Rules;")
                    for r in payload.get("rules", []):
                        conn.execute("INSERT INTO Rules (rule_id, priority, target_entity, conditions, actions) VALUES (?, ?, ?, ?, ?);",
                                     (r["rule_id"], r["priority"], r["target_entity"], json.dumps(r.get("conditions", [])), json.dumps(r.get("actions", []))))
                        
                    # Sync calendar events
                    conn.execute("DELETE FROM Scheduled_Events;")
                    for ev in payload.get("events", []):
                        conn.execute("INSERT INTO Scheduled_Events (event_id, trigger_minute, title, description) VALUES (?, ?, ?, ?);",
                                     (ev["event_id"], ev["trigger_minute"], ev["title"], ev["description"]))

                    # Sync Setup Questions
                    conn.execute("DELETE FROM Story_Setup;")
                    for q in payload.get("setup_questions", []):
                        conn.execute("INSERT INTO Story_Setup (setup_id, question, type, options, max_selections, priority) VALUES (?, ?, ?, ?, ?, ?);",
                                     (q["setup_id"], q["question"], q["type"], json.dumps(q.get("options", [])), q.get("max_selections", 1), q.get("priority", 0)))

                    # Sync Lore Book
                    conn.execute("DELETE FROM Lore_Book;")
                    for l in payload.get("lore", []):
                        conn.execute("INSERT INTO Lore_Book (entry_id, category, name, keywords, content) VALUES (?, ?, ?, ?, ?);",
                                     (l["entry_id"], l["category"], l["name"], l.get("keywords", ""), l.get("text", "")))
                    
                    conn.commit()

                # If folder-backed, decompile database back into text files
                if is_folder:
                    from axiom.library import sync_source_from_db
                    sync_source_from_db(str(db_path), uni_path)

                self.send_json({"status": "success"})
            except Exception as exc:
                self.send_error_json(500, str(exc))

        elif path == "/api/creator/file":
            uni_path = query_params_from_url(self.path).get("universe", "")
            rel_path = query_params_from_url(self.path).get("rel_path", "")
            content = payload.get("content", "")
            if not uni_path or not rel_path:
                self.send_error_json(400, "Missing parameters")
                return
            if not _is_confined_universe_path(uni_path, allow_bundled=False):
                self.send_error_json(403, "Universe path must stay within the user universes directory")
                return
            try:
                uni_root = Path(uni_path).resolve()
                target = (uni_root / rel_path).resolve()
                if target.is_relative_to(uni_root) and target != uni_root:
                    from axiom.compile import compile_universe
                    before = target.read_bytes() if target.is_file() else None
                    target.write_text(content, encoding="utf-8")
                    try:
                        compile_universe(uni_path, str(Path(uni_path) / ".axiom-cache" / "universe.db"), force=True)
                    except Exception:  # a file that breaks the world is not kept
                        if before is None:
                            target.unlink()
                        else:
                            target.write_bytes(before)
                        raise

                    self.send_json({"status": "success"})
                else:
                    self.send_error_json(403, "Invalid file path")
            except Exception as exc:
                self.send_error_json(500, str(exc))

        elif path == "/api/creator/convert":
            uni_path = payload.get("universe_path", "")
            if not uni_path:
                self.send_error_json(400, "Universe database not found")
                return
            if not _is_confined_universe_path(uni_path, allow_bundled=False):
                self.send_error_json(403, "Universe path must stay within the user universes directory")
                return
            if not Path(uni_path).exists():
                self.send_error_json(400, "Universe database not found")
                return
            try:
                from axiom.library import convert_flat_db_to_folder
                converted = convert_flat_db_to_folder(uni_path)
                self.send_json({
                    "status": "success",
                    "new_path": str(converted.get("source_dir", "")),
                    "db_path": str(converted.get("db_path", "")),
                })
            except Exception as exc:
                self.send_error_json(500, str(exc))

        elif path == "/api/creator/populate":
            uni_path = query_params_from_url(self.path).get("universe", "")
            targets = payload.get("targets", [])
            prompt = payload.get("prompt", "")
            preview = payload.get("preview", False)

            if not uni_path or not targets:
                self.send_error_json(400, "Missing parameters")
                return
            if not _is_confined_universe_path(uni_path, allow_bundled=False):
                self.send_error_json(403, "Universe path must stay within the user universes directory")
                return

            db_path = _ensure_universe_db(uni_path)
            is_folder = Path(uni_path).is_dir()

            try:
                cfg = load_config()
                from axiom.session import resolve_llm_backend
                from axiom.populate import POPULATE_TARGETS, ordered_targets
                
                # Build target functions
                llm = resolve_llm_backend(cfg)
                
                # Support preview/diff on both folder universes and flat .db files
                temp_db = str(db_path)
                if preview:
                    temp_path = _populate_preview_path(uni_path)
                    temp_path.parent.mkdir(parents=True, exist_ok=True)
                    temp_path.unlink(missing_ok=True)
                    _copy_db(db_path, temp_path)
                    temp_db = str(temp_path)

                pop_mode = "custom" if (prompt or "").strip() else "auto"
                custom_text = (prompt or "").strip() or None
                counts = {}
                for t in ordered_targets(targets):
                    func = POPULATE_TARGETS.get(t)
                    if func:
                        counts[t] = func(temp_db, mode=pop_mode, custom_text=custom_text, llm=llm)
                if not counts:
                    self.send_error_json(400, f"No valid populate targets in {targets!r}")
                    return

                if preview:
                    self.send_json({"status": "success", "counts": counts, "diff": _definition_diff(db_path, temp_db)})
                else:
                    # Save and decompile if folder
                    if is_folder:
                        from axiom.library import sync_source_from_db
                        sync_source_from_db(str(db_path), uni_path)
                    self.send_json({"status": "success", "counts": counts})
            except Exception as exc:
                self.send_error_json(500, str(exc))

        elif path == "/api/creator/populate/apply":
            uni_path = query_params_from_url(self.path).get("universe", "")
            if not uni_path:
                self.send_error_json(400, "Missing parameters")
                return
            if not _is_confined_universe_path(uni_path, allow_bundled=False):
                self.send_error_json(403, "Universe path must stay within the user universes directory")
                return
            try:
                is_folder = Path(uni_path).is_dir()
                db_path = (Path(uni_path) / ".axiom-cache" / "universe.db") if is_folder else Path(uni_path)
                temp_db = _populate_preview_path(uni_path)
                if temp_db.exists():
                    _copy_db(temp_db, db_path)
                    temp_db.unlink()
                    
                    if is_folder:
                        from axiom.library import sync_source_from_db
                        sync_source_from_db(str(db_path), uni_path)
                        
                    self.send_json({"status": "success"})
                else:
                    self.send_error_json(404, "No proposed populated preview found.")
            except Exception as exc:
                self.send_error_json(500, str(exc))

        elif path == "/api/audio/volume":
            # Volume setter no-op/success (volume resolved client side on HTML Audio loops)
            self.send_json({"status": "success"})

        elif path == "/api/saves/duplicate":
            uni_path = payload.get("universe_path", "")
            save_id = payload.get("save_id", "")
            name = payload.get("name")
            if not uni_path or not save_id:
                self.send_error_json(400, "Missing parameters")
                return
            if not _is_confined_universe_path(uni_path, allow_bundled=True):
                self.send_error_json(403, "Universe path must stay within the universes directory")
                return
            db_path = Path(uni_path)
            if db_path.is_dir():
                db_path = db_path / ".axiom-cache" / "universe.db"
            try:
                from axiom.savestore import duplicate_save
                info = duplicate_save(str(db_path), save_id, player_name=name)
                self.send_json({"status": "success", "save_id": info["save_id"], "db_path": info["db_path"]})
            except Exception as exc:
                self.send_error_json(500, str(exc))

        elif path == "/api/saves/rename":
            uni_path = payload.get("universe_path", "")
            save_id = payload.get("save_id", "")
            name = (payload.get("name") or "").strip()
            if not uni_path or not save_id or not name:
                self.send_error_json(400, "Missing parameters")
                return
            if not _is_confined_universe_path(uni_path, allow_bundled=True):
                self.send_error_json(403, "Universe path must stay within the universes directory")
                return
            db_path = Path(uni_path)
            if db_path.is_dir():
                db_path = db_path / ".axiom-cache" / "universe.db"
            try:
                from axiom.savestore import rename_save
                ok = rename_save(str(db_path), save_id, name)
                if ok:
                    self.send_json({"status": "success", "name": name})
                else:
                    self.send_error_json(404, "Save not found")
            except Exception as exc:
                self.send_error_json(500, str(exc))

        elif path == "/api/saves/unpack":
            # JSON path fallback (tests). Browser uses multipart handle_api_upload.
            archive = payload.get("path", "").strip()
            uni_path = payload.get("universe_path", "")
            force = bool(payload.get("force"))
            if not archive or not uni_path:
                self.send_error_json(400, "Missing path or universe_path")
                return
            p_arch = Path(archive)
            if p_arch.exists() and (not p_arch.is_file() or p_arch.suffix.lower() not in (".axiomsave", ".zip")):
                self.send_error_json(403, "Save archive must be a .axiomsave or .zip file")
                return
            self._unpack_save_archive(archive, uni_path, force)

        elif path == "/api/universes/export":
            uni_path = payload.get("path") or payload.get("universe_path") or ""
            if not uni_path:
                self.send_error_json(400, "Missing path")
                return
            self._export_universe_file(uni_path)

        elif path == "/api/mods/generate":
            prompt = payload.get("prompt", "").strip()
            if not prompt:
                self.send_error_json(400, "Missing 'prompt' in request payload")
                return
            creator = _mod_creator_or_error(self)
            if creator is None:
                return
            changed = str(payload.get("mod_id") or "").strip()  # an installed mod to change, or nothing for a new one
            try:
                result = creator.change_mod(changed, prompt) if changed else creator.generate_mod(prompt)
                self.send_json(_generated_mod_json(result))
            except Exception as exc:
                self.send_error_json(500, str(exc))

        elif path == "/api/mods/fix":
            problem = str(payload.get("problem") or "").strip()
            if not problem:
                self.send_error_json(400, "Missing 'problem' in request payload")
                return
            creator = _mod_creator_or_error(self)
            if creator is None:
                return
            staged = _staged_dir_or_error(self, creator, payload)
            if staged is None:
                return
            try:
                self.send_json(_generated_mod_json(creator.fix_mod(staged, problem)))
            except Exception as exc:
                self.send_error_json(500, str(exc))

        elif path == "/api/mods/apply":
            if not str(payload.get("staged_dir") or "").strip():
                self.send_error_json(400, "Missing 'staged_dir' in request payload")
                return
            creator = _mod_creator_or_error(self)
            if creator is None:
                return
            if self._reject_if_turn_busy():  # the mod starts at once
                return
            resolved_staged = _staged_dir_or_error(self, creator, payload)
            if resolved_staged is None:
                return
            expected_mod_id = payload.get("mod_id")
            if isinstance(expected_mod_id, str):
                expected_mod_id = expected_mod_id.strip() or None
            else:
                expected_mod_id = None
            try:
                installed_path, axmod_path = creator.apply_generated_mod(
                    str(resolved_staged),
                    expected_mod_id=expected_mod_id,
                )
                outcome, reason = creator.start_applied_mod(Path(installed_path).name)
                self.send_json({
                    "status": "success",
                    "outcome": outcome,
                    "reason": reason,
                    "installed_path": str(installed_path),
                    "axmod_path": str(axmod_path) if axmod_path else None,
                })
            except creator.ModTestsFailedError as exc:
                self.send_error_json(422, f"Mod validation/tests failed: {exc}")
            except Exception as exc:
                self.send_error_json(500, f"Failed to apply generated mod: {exc}")

        elif path == "/api/mods/uninstall":
            if self._reject_if_turn_busy():
                return
            from axiom.kernel.loader import disable_mod_hot
            from axiom.kernel.store import StoreError, uninstall_mod
            mod_id = str(payload.get("mod_id") or "").strip()
            try:
                uninstall_mod(mod_id)
                self.send_json({"status": "success", "outcome": disable_mod_hot(mod_id)})
            except StoreError as exc:
                self.send_error_json(400, str(exc))
            except Exception as exc:
                self.send_error_json(500, str(exc))

        elif path == "/api/mods/toggle":
            mod_id = payload.get("mod_id", "").strip()
            if not mod_id:
                self.send_error_json(400, "Missing 'mod_id' in request payload")
                return
            with TURN_BUSY_LOCK:
                busy = TURN_BUSY
            # A mod that never gives the hand back holds the turn: it can still be turned off.
            if (busy and payload.get("enabled") is not False) and self._reject_if_turn_busy():
                return
            try:
                from axiom.cli.mods_cmd import discover_installed_mods
                from axiom.kernel.loader import (
                    disable_mod_hot,
                    enable_mod_hot,
                    get_load_state,
                    is_mod_enabled_in_config,
                    set_mod_enabled,
                )
                cfg = load_config()
                manifest_map = {m.id: m for m, _ in discover_installed_mods()}
                manifest = manifest_map.get(mod_id)
                if manifest is None:
                    self.send_error_json(404, f"Unknown mod_id: {mod_id}")
                    return
                current_enabled = is_mod_enabled_in_config(mod_id, cfg, manifest)
                desired = payload.get("enabled")
                new_state = (not current_enabled) if desired is None else bool(desired)
                set_mod_enabled(cfg, mod_id, new_state)
                save_config(cfg)
                dependents: list[str] = []
                reason = ""
                if new_state:
                    hot_result = enable_mod_hot(mod_id, config=cfg)
                    if hot_result == "failed":
                        from axiom.kernel.loader import get_mod_status
                        reason = getattr(get_mod_status(mod_id), "reason", "") or hot_result
                else:
                    state = get_load_state()
                    dependents = list(state.dependents_of(mod_id)) if state is not None else []
                    if busy:
                        hot_result = "next_launch"
                    elif mod_id == "axiom.ui.web":
                        if state is not None and mod_id in state.statuses:
                            from axiom.kernel.loader import STATE_NEXT_LAUNCH
                            state.statuses[mod_id].state = STATE_NEXT_LAUNCH
                            state.statuses[mod_id].reason = "Disabled by the user. Takes effect at next launch (active web interface)."
                            # Cascade STATE_NEXT_LAUNCH to dependents of axiom.ui.web (BFS).
                            queue = list(state.dependents_of(mod_id))
                            seen = {mod_id}
                            while queue:
                                dep_id = queue.pop(0)
                                if dep_id in seen:
                                    continue
                                seen.add(dep_id)
                                if dep_id in state.statuses and state.statuses[dep_id].is_loaded:
                                    state.statuses[dep_id].state = STATE_NEXT_LAUNCH
                                    state.statuses[dep_id].reason = (
                                        f"Required dependency '{mod_id}' will be disabled at next launch."
                                    )
                                    queue.extend(state.dependents_of(dep_id))
                        hot_result = "next_launch"
                    else:
                        from axiom.kernel.loader import active_mods, stopped_with
                        before = active_mods()
                        hot_result = disable_mod_hot(mod_id)
                        if hot_result == "now":
                            dependents = stopped_with(mod_id, before)
                self.send_json({
                    "status": "success",
                    "mod_id": mod_id,
                    "enabled": new_state,
                    "hot_result": hot_result,
                    "reason": reason,
                    "dependents": dependents,
                })
            except Exception as exc:
                self.send_error_json(500, f"Failed to toggle mod: {exc}")

        elif path == "/api/mods/first-choice":
            from axiom.kernel.loader import choose_mods, disable_mod_hot
            from axiom.paths import get_settings_file
            if get_settings_file().exists():
                self.send_error_json(409, "The mods were already chosen; use the mods manager")
                return
            try:
                cfg = load_config()
                if payload.get("language") in get_translations_dict():
                    cfg.language = payload["language"]
                turned_off = choose_mods(cfg, str(payload.get("choice", "")))
            except ValueError as exc:
                self.send_error_json(400, str(exc))
                return
            save_config(cfg)
            from core.localization import reload_translations
            reload_translations()  # the texts of the server follow the language chosen
            for mod_id in turned_off:
                disable_mod_hot(mod_id)
            self.send_json({"status": "success", "turned_off": turned_off})

        elif path == "/api/mods/order":
            order = payload.get("order")
            if not isinstance(order, list) or not all(isinstance(x, str) for x in order):
                self.send_error_json(400, "'order' must be a list of mod ID strings")
                return
            try:
                from axiom.kernel.loader import set_user_mod_order
                cfg = load_config()
                set_user_mod_order(cfg, order)
                save_config(cfg)
                overview = _build_mods_overview(cfg)
                overview["status"] = "success"
                self.send_json(overview)
            except Exception as exc:
                self.send_error_json(500, f"Failed to update mod order: {exc}")

        elif path == "/api/stores/add":
            from axiom.kernel import stores
            store, problem = _read_store(str(payload.get("address") or ""))
            if store is None:
                self.send_error_json(400, problem)
                return
            self.send_json({"status": "success", "address": stores.add_store(store.address).address})

        elif path == "/api/stores/remove":
            from axiom.kernel.stores import remove_store
            self.send_json({"status": "success", "removed": remove_store(str(payload.get("address") or ""))})

        elif path == "/api/stores/install":
            if self._reject_if_turn_busy():  # the mod starts at once
                return
            from axiom.kernel import stores
            from axiom.mod_data import check_mod
            address = str(payload.get("address") or "")
            if address not in [s["address"] for s in stores.added_stores()]:
                self.send_error_json(404, "Unknown store")
                return
            try:
                manifest, outcome, reason = stores.install_and_start_from_store(
                    address, str(payload.get("mod_id") or ""), check_mod)
                self.send_json({"status": "success", "mod_id": manifest.id, "name": manifest.localized_name(),
                                "outcome": outcome, "reason": reason})
            except (stores.StoreError, OSError) as exc:
                self.send_error_json(400, str(exc))
            except Exception as exc:
                self.send_error_json(500, str(exc))

        elif path == "/api/store/install":
            mod_id = payload.get("mod_id", "").strip()
            version = payload.get("version")
            repo = payload.get("repo")
            dest = payload.get("dest")
            if not mod_id:
                self.send_error_json(400, "Missing 'mod_id' in request payload")
                return
            ok_repo, repo_err = _validate_store_repo_url(repo)
            if not ok_repo:
                self.send_error_json(403, repo_err)
                return
            try:
                from axiom.kernel.loader import get_user_mods_dir
                from axiom.kernel.store import install_mod_from_store
                kwargs = {"version": version, "repo_url": repo, "enable": True}
                if dest:
                    user_mods_root = get_user_mods_dir()
                    resolved_dest = Path(str(dest)).resolve()
                    if not resolved_dest.is_relative_to(user_mods_root):
                        self.send_error_json(403, "dest must stay within the user mods directory")
                        return
                    kwargs["dest_dir"] = str(resolved_dest)
                installed_path = install_mod_from_store(mod_id, **kwargs)
                self.send_json({
                    "status": "success",
                    "mod_id": mod_id,
                    "installed_path": str(installed_path),
                })
            except Exception as exc:
                self.send_error_json(500, f"Store installation failed: {exc}")

        else:
            self.send_error_json(404, "Not Found")



    def _stream_session_turn(self, *, player_input: str, intents, travel_to: str | None = None) -> None:
        """SSE turn: status / token / done / error / cancelled events."""

        def emit(event: str, data) -> None:
            payload = json.dumps(data, ensure_ascii=False)
            try:
                self.wfile.write(f"event: {event}\ndata: {payload}\n\n".encode("utf-8"))
                self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError, OSError):
                pass

        self.send_response(200)
        self.send_cors_headers()
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("X-Accel-Buffering", "no")
        self.end_headers()

        snapshot, err_status, err_msg = execute_session_turn(
            player_input=player_input,
            intents=intents,
            travel_to=travel_to,
            on_token=lambda tok: emit("token", {"text": tok}),
            on_status=lambda msg: emit("status", {"message": msg}),
        )
        from axiom.kernel.loader import take_stopped_mods
        stopped = take_stopped_mods()
        if stopped:
            emit("mods_stopped", {"names": stopped})
        if err_status:
            is_cancel = err_status == 409 and "cancel" in (err_msg or "").lower()
            event = "cancelled" if is_cancel else "error"
            emit(event, {"error": err_msg, "status": err_status})
            return
        emit("done", snapshot)

    def handle_api_upload(self, path: str, fields: dict, files: dict) -> None:
        """Multipart uploads for universe/save import (browser file pickers)."""
        import tempfile

        def _write_upload(key: str, allowed: tuple[str, ...]) -> Path:
            item = files.get(key) or files.get("file")
            if not item:
                raise ValueError("Missing file")
            name = Path(item["filename"]).name
            suffix = Path(name).suffix.lower()
            if suffix not in allowed:
                raise ValueError(f"Unsupported file type: {suffix or '(none)'}")
            tmp = Path(tempfile.mkdtemp(prefix="axiom_upload_")) / name
            tmp.write_bytes(item["data"])
            return tmp

        if path == "/api/universes/import":
            try:
                tmp = _write_upload("file", (".axiom",))
            except ValueError as exc:
                self.send_error_json(400, str(exc))
                return
            try:
                from axiom.package import unpack_universe
                universes_dir = get_universes_dir()
                universes_dir.mkdir(parents=True, exist_ok=True)
                dest_folder = unpack_universe(str(tmp), str(universes_dir))
                self.send_json({"status": "success", "path": str(dest_folder)})
            except Exception as exc:
                self.send_error_json(500, str(exc))
            finally:
                import shutil
                shutil.rmtree(tmp.parent, ignore_errors=True)

        elif path == "/api/mods/install":
            if self._reject_if_turn_busy():  # the mod starts at once
                return
            try:
                tmp = _write_upload("file", (".axmod", ".zip"))
            except ValueError as exc:
                self.send_error_json(400, str(exc))
                return
            from axiom.kernel.store import StoreError, install_and_start
            from axiom.mod_data import check_mod
            try:
                manifest, outcome, reason = install_and_start(tmp, check_mod)
                self.send_json({"status": "success", "mod_id": manifest.id, "name": manifest.name,
                                "outcome": outcome, "reason": reason})
            except StoreError as exc:
                self.send_error_json(400, str(exc))
            except Exception as exc:
                self.send_error_json(500, str(exc))
            finally:
                import shutil
                shutil.rmtree(tmp.parent, ignore_errors=True)

        elif path == "/api/universes/import-st":
            from axiom.kernel.loader import is_mod_usable
            cfg = load_config()
            if not is_mod_usable("axiom.sillytavern", cfg):
                self.send_error_json(403, "SillyTavern importer mod (axiom.sillytavern) is disabled or unavailable.")
                return
            try:
                tmp = _write_upload("file", (".png", ".json"))
            except ValueError as exc:
                self.send_error_json(400, str(exc))
                return
            try:
                # Reuse the JSON path handler by pointing it at the temp file.
                self.handle_api_post(path, {"path": str(tmp)})
            finally:
                import shutil
                shutil.rmtree(tmp.parent, ignore_errors=True)

        elif path == "/api/saves/unpack":
            uni_path = fields.get("universe_path") or fields.get("universe") or ""
            force = (fields.get("force") or "").lower() in ("1", "true", "yes")
            if not uni_path:
                self.send_error_json(400, "Missing universe_path")
                return
            try:
                tmp = _write_upload("file", (".axiomsave", ".zip"))
            except ValueError as exc:
                self.send_error_json(400, str(exc))
                return
            try:
                self._unpack_save_archive(str(tmp), uni_path, force)
            finally:
                import shutil
                shutil.rmtree(tmp.parent, ignore_errors=True)

        else:
            self.send_error_json(404, "Not Found")

    def _export_universe_file(self, uni_path: str) -> None:
        import tempfile
        from axiom.package import pack_universe, export_db_to_axiom, PackageError

        if not _is_confined_universe_path(uni_path, allow_bundled=True):
            self.send_error_json(403, "Universe path must stay within the universes directory")
            return
        target = Path(uni_path)
        if not target.exists():
            self.send_error_json(400, "Universe path does not exist")
            return
        fd, tmp_name = tempfile.mkstemp(suffix=".axiom")
        os.close(fd)
        tmp = Path(tmp_name)
        try:
            if target.is_dir():
                pack_universe(target, tmp)
                fname = f"{target.name}.axiom"
            else:
                export_db_to_axiom(target, tmp)
                fname = f"{target.stem}.axiom"
            self.send_download(tmp, fname)
        except PackageError as exc:
            self.send_error_json(400, str(exc))
        except Exception as exc:
            self.send_error_json(500, str(exc))
        finally:
            tmp.unlink(missing_ok=True)

    def _pack_save_file(self, uni_path: str, save_id: str) -> None:
        import tempfile
        from axiom.savestore import pack_save, SaveStoreError

        db_path = Path(uni_path)
        if db_path.is_dir():
            db_path = db_path / ".axiom-cache" / "universe.db"
        fd, tmp_name = tempfile.mkstemp(suffix=".axiomsave")
        os.close(fd)
        tmp = Path(tmp_name)
        try:
            pack_save(str(db_path), save_id, tmp)
            self.send_download(tmp, f"{save_id[:8]}.axiomsave")
        except SaveStoreError as exc:
            self.send_error_json(400, str(exc))
        except Exception as exc:
            self.send_error_json(500, str(exc))
        finally:
            tmp.unlink(missing_ok=True)

    def _unpack_save_archive(self, archive: str, uni_path: str, force: bool) -> None:
        from axiom.savestore import unpack_save, SaveStoreError

        if not _is_confined_universe_path(uni_path, allow_bundled=True):
            self.send_error_json(403, "Universe path must stay within the universes directory")
            return
        db_path = Path(uni_path)
        if db_path.is_dir():
            db_path = db_path / ".axiom-cache" / "universe.db"
        try:
            info = unpack_save(archive, str(db_path), force=force)
            self.send_json({"status": "success", "save_id": info["save_id"], "db_path": info["db_path"]})
        except SaveStoreError as exc:
            msg = str(exc)
            if "Use force" in msg or "force" in msg.lower():
                self.send_json({"needs_force": True, "error": msg}, status=409)
            else:
                self.send_error_json(400, msg)
        except Exception as exc:
            self.send_error_json(500, str(exc))

def reset_living_memory_buffer() -> None:
    """Clear the pending narrative buffer (e.g. on new session / hardcore wipe)."""
    from axiom.kernel.loader import get_kernel_registry
    lm_svc = get_kernel_registry().get_service("living_memory")  # None when the mod is off
    if lm_svc is not None:
        lm_svc.reset()


def schedule_living_memory_after_turn(narrative_text: str) -> None:
    """No-op kept for backward compatibility.
    Living memory accumulation is handled directly by Session._post_turn_pipeline.
    """
    pass


def run_living_memory_extract_now(*, force_catchup: bool = False) -> dict:
    """Synchronous extract for the Memory UI button (or API)."""
    if ACTIVE_SESSION is None:
        return {"status": "error", "error": "No active session", "facts_stored": 0}
    return ACTIVE_SESSION.run_living_memory_extract_now(force_catchup=force_catchup)


def build_memory_snapshot() -> dict:
    """The story so far + facts + beliefs + mental models (web Memory UI)."""
    if ACTIVE_SESSION is None:
        raise RuntimeError("No active session")
    snapshot = ACTIVE_SESSION.get_memory_snapshot()
    memory = ACTIVE_SESSION.kernel_registry.get_service("living_memory")
    story = getattr(memory, "story_so_far", None)
    snapshot["story"] = (
        story(ACTIVE_SESSION._db_path, ACTIVE_SESSION._save_id, ACTIVE_SESSION._turn_id) if callable(story) else ""
    )
    from axiom.config import memory_mode_is_living
    snapshot["living"] = memory_mode_is_living(load_config())
    return snapshot


def session_names(db_path: str) -> dict:
    """What the page needs to show names instead of ids: places, characters, stats."""
    from axiom.translations import translated_names
    words = translated_names(db_path)
    names: dict = {"places": {}, "entities": {}, "stats": {}, "words": words}
    with get_connection(db_path) as conn:
        for row in conn.execute("SELECT entity_id, name FROM Entities;"):
            names["entities"][row["entity_id"]] = row["name"]
        for row in conn.execute("SELECT location_id, name FROM Locations;"):
            names["places"][row["location_id"]] = words.get(row["name"], row["name"])
        for row in conn.execute("SELECT stat_id, name, description, parameters FROM Stat_Definitions;"):
            try:
                params = json.loads(row["parameters"] or "{}")
            except ValueError:
                params = {}
            params = params if isinstance(params, dict) else {}
            names["stats"][row["stat_id"]] = {
                "name": row["name"], "label": words.get(row["name"], row["name"]), "description": row["description"] or "",
                "min": params.get("min"), "max": params.get("max"),
            }
    return names


def _config_from_payload(payload: dict) -> AppConfig:
    """The saved settings, with those of payload["config"] (not saved) on top."""
    import dataclasses
    cfg = load_config()
    typed = payload.get("config")
    if isinstance(typed, dict):
        fields = {f.name for f in dataclasses.fields(AppConfig)} - {"mod_settings"}
        cfg = dataclasses.replace(cfg, **{k: v for k, v in typed.items() if k in fields})
    return cfg


def _narrator(cfg: AppConfig):
    """The AI these settings describe (the slot of axiom.turn only knows the saved ones)."""
    from axiom.kernel.loader import get_kernel_registry
    from axiom.session import resolve_llm_backend
    providers = get_kernel_registry().get_service("providers")
    return providers.get_backend(cfg) if providers is not None else resolve_llm_backend(cfg)


def ai_status(cfg: AppConfig) -> dict:
    """Can one play? {"ready", "backend", "error"}, without asking the AI for a text."""
    backend = (cfg.llm_backend or "universal").lower().strip()
    try:
        llm = _narrator(cfg)
        ready = llm.is_available() if backend in ("universal", "ollama") else True
        return {"ready": bool(ready), "backend": backend, "error": "" if ready else "unreachable"}
    except Exception as exc:  # noqa: BLE001 — "no key", "no provider": the page says what to do
        return {"ready": False, "backend": backend, "error": str(exc)}


def _resolve_universe_db_path(uni_path: str | None) -> str | None:
    """Compiled universe.db for a folder/flat path, or the active session db."""
    if uni_path:
        db_path = Path(uni_path)
        if db_path.is_dir():
            db_path = db_path / ".axiom-cache" / "universe.db"
        if db_path.exists():
            return str(db_path)
        return None
    if ACTIVE_SESSION is not None:
        return ACTIVE_SESSION._db_path
    return None


def _plays_universe(save_db: str, universe_db: str) -> bool:
    """True if this save file was started from this universe."""
    try:
        with get_connection(save_db) as conn:
            row = conn.execute("SELECT value FROM Save_Meta WHERE key = 'universe_db';").fetchone()
        return bool(row and row[0]) and Path(row[0]).resolve() == Path(universe_db).resolve()
    except (sqlite3.Error, OSError):
        return False


def resolve_player_entity_id(session=None) -> str:
    """Real player entity id (never assume the literal key 'player')."""
    sess = session or ACTIVE_SESSION
    if sess is not None and hasattr(sess, "resolve_player_entity_id"):
        return sess.resolve_player_entity_id()
    return "player"


def recent_narrative_text(max_entries: int = 8) -> str:
    """Last N narrator turns, for canonize. Mirrors tabletop_view._recent_narrative."""
    if ACTIVE_SESSION is None:
        return ""
    try:
        with get_connection(ACTIVE_SESSION._db_path) as conn:
            rows = conn.execute(
                "SELECT payload FROM Event_Log "
                "WHERE save_id = ? AND event_type = 'narrative_text' "
                "ORDER BY event_id DESC LIMIT ?;",
                (ACTIVE_SESSION._save_id, max_entries),
            ).fetchall()
    except Exception:
        return ""
    chunks: list[str] = []
    for r in reversed(rows):
        try:
            p = json.loads(r["payload"])
        except Exception:
            continue
        if isinstance(p, dict) and isinstance(p.get("variants"), list):
            idx = int(p.get("active") or 0)
            variants = p["variants"]
            text = variants[idx] if 0 <= idx < len(variants) else (variants[0] if variants else "")
        elif isinstance(p, dict):
            text = p.get("text") or ""
        else:
            text = str(p or "")
        if text.strip():
            chunks.append(text.strip())
    return "\n\n".join(chunks)


def request_turn_cancel() -> int:
    """Arm the cooperative cancel flag. Returns 1 if a turn is in flight."""
    TURN_CANCEL.set()
    with TURN_BUSY_LOCK:
        return 1 if TURN_BUSY else 0


def execute_session_turn(
    *,
    player_input: str = "",
    intents=None,
    travel_to: str | None = None,
    on_token=None,
    on_status=None,
):
    """Run one Session.take_turn / take_turn_multiplayer.

    Returns (snapshot_or_None, err_status_or_None, err_msg_or_None).
    """
    global TURN_BUSY
    from axiom.backends.base import GenerationCancelled
    from axiom.world_map import TravelError

    if not ACTIVE_SESSION:
        return None, 400, "No active session loaded"
    if not (player_input or "").strip() and not intents:
        return None, 400, "Missing input text or intents"

    with TURN_BUSY_LOCK:
        if TURN_BUSY:
            return None, 409, "A turn is already in progress"
        TURN_BUSY = True
    TURN_CANCEL.clear()

    try:
        verbosity = resolve_session_verbosity()
        player_id = resolve_player_entity_id(ACTIVE_SESSION)
        llm = getattr(ACTIVE_SESSION, "_llm", None)
        hero = getattr(ACTIVE_SESSION, "_hero_llm", None)
        if llm is not None:
            llm.cancel_event = TURN_CANCEL
        if hero is not None:
            hero.cancel_event = TURN_CANCEL

        with ACTIVE_SESSION_LOCK:
            if ACTIVE_SESSION is None:
                return None, 400, "No active session loaded"
            if intents and isinstance(intents, dict):
                res = ACTIVE_SESSION.take_turn_multiplayer(
                    intents,
                    verbosity_level=verbosity,
                    on_token=on_token,
                    on_status=on_status,
                )
            else:
                res = ACTIVE_SESSION.take_turn(
                    player_input,
                    player_id=player_id,
                    verbosity_level=verbosity,
                    on_token=on_token,
                    on_status=on_status,
                    **({"travel_to": travel_to} if travel_to else {}),
                )

            snapshot = ACTIVE_SESSION.get_state_snapshot(include_history=True, last_result=res)
        return snapshot, None, None
    except GenerationCancelled as exc:
        return None, 409, str(exc) or "Generation cancelled by user."
    except TravelError as exc:
        return None, 409, f"travel_{exc.code}"  # a text of the page
    except Exception as exc:
        logger.exception("Session turn failed")
        return None, 500, str(exc)
    finally:
        with TURN_BUSY_LOCK:
            TURN_BUSY = False
        if ACTIVE_SESSION is not None:
            llm = getattr(ACTIVE_SESSION, "_llm", None)
            hero = getattr(ACTIVE_SESSION, "_hero_llm", None)
            if llm is not None:
                llm.cancel_event = None
            if hero is not None:
                hero.cancel_event = None


def resolve_session_verbosity() -> str:
    """Narrator verbosity for web turns: universe meta if set, else Settings."""
    if ACTIVE_SESSION is not None and hasattr(ACTIVE_SESSION, "resolve_verbosity"):
        return ACTIVE_SESSION.resolve_verbosity()
    from axiom.config import get_default_verbosity
    return get_default_verbosity()


def build_session_snapshot(include_history: bool = True) -> dict:
    """Common response payload shared by every /api/session/* endpoint."""
    if ACTIVE_SESSION is None:
        raise RuntimeError("No active session loaded")
    return ACTIVE_SESSION.get_state_snapshot(include_history=include_history)


def is_player_death_triggered(result) -> bool:
    """Scan a TurnResult's triggered rules for a Player_Death event."""
    from axiom.session import is_player_death_triggered as _death_check
    return _death_check(result)


def perform_hardcore_deletion(db_path: str, save_id: str) -> bool:
    """Irrevocably delete a Hardcore save: fail-safe backup, WAL flush, then
    the same save+assets+vector-store deletion /api/saves/delete uses.

    Mirrors workers/hardcore_worker.py::HardcoreWorker._execute() (backup,
    WAL checkpoint, row deletion, vector/asset cleanup) minus its Qt-thread
    lock-release choreography: the web server holds no long-lived handles
    across requests (each get_connection() is closed within its own request),
    so there is nothing analogous to release before deleting.
    """
    import shutil
    import sqlite3
    from contextlib import closing

    try:
        from axiom.backup import create_auto_backup
        create_auto_backup(db_path, "hardcore_death")
    except Exception:
        logger.warning("Hardcore auto-backup failed (non-fatal).", exc_info=True)

    try:
        with closing(sqlite3.connect(db_path, timeout=2.0)) as conn:
            conn.execute("PRAGMA wal_checkpoint(TRUNCATE);")
            conn.execute("PRAGMA journal_mode=DELETE;")
    except sqlite3.Error:
        logger.warning("Hardcore WAL flush failed (non-fatal).", exc_info=True)

    from axiom.savestore import delete_save
    deleted = delete_save(db_path, save_id)
    if deleted:
        from axiom import paths
        vector_dir = paths.get_vector_dir() / save_id
        if vector_dir.exists():
            shutil.rmtree(str(vector_dir))
    return deleted

# Helper to read player name from saves table
def player_name_from_save(db_path: str, save_id: str) -> str:
    try:
        with get_connection(db_path) as conn:
            row = conn.execute("SELECT player_name FROM Saves WHERE save_id=?;", (save_id,)).fetchone()
            return row["player_name"] if row else "Alice"
    except Exception:
        return "Alice"

def help_contents() -> dict:
    """The pages of the help and the tutorials; empty when the help mod is off."""
    from axiom.kernel.registry import get_active_registry
    service = get_active_registry().get_service("help_system")
    return service.contents() if service is not None else {"pages": {}, "tutorials": {}, "done": []}


# URL parameter parsing helpers
_OPTIONS_MOD = "axiom.options"


def _options_service():
    from axiom.kernel.loader import get_kernel_registry
    return get_kernel_registry().get_service("options")


def _options_table(service, cfg: AppConfig) -> dict:
    """What the page shows of the options, and ``chosen``, which it gives back until they are saved."""
    table = service.table(cfg)
    entries = service.entries()
    for option in table["options"]:
        option.update(min=entries[option["id"]].get("min", 0), max=entries[option["id"]].get("max", 9999))
    mine = cfg.mod_settings.get(_OPTIONS_MOD) or {}
    return {**table, "chosen": {k: mine[k] for k in ("profile", "values", "profiles") if k in mine}}


def _web_ui_service():
    """The `web_ui` service of the axiom.ui.web mod in the process modpack (None if absent)."""
    from axiom.kernel.loader import get_kernel_registry
    return get_kernel_registry().get_service("web_ui")


def query_params_from_url(url: str) -> dict:
    parsed = urllib.parse.urlparse(url)
    params = urllib.parse.parse_qs(parsed.query)
    return {k: v[0] for k, v in params.items()}
