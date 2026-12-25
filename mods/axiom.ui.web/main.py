"""mods/axiom.ui.web/main.py

The web interface of Axiom AI. This file provides the public 'web_ui' service
(start, stop, and the slots other mods fill: side panels, settings tabs, action
buttons); `server.py` answers the browser and `static/` holds the pages.
"""

from __future__ import annotations

import json
import math
import threading
import webbrowser
from typing import Any

from axiom.kernel.context import ModContext
from axiom.logger import logger


class WebUIService:
    """Public service exposed by axiom.ui.web."""

    def __init__(self, ctx: ModContext) -> None:
        self._ctx = ctx
        self._server = None
        self._server_thread: threading.Thread | None = None

    # ------------------------------------------------------------------
    # Extension slots (rendered by the SPA: no mod JavaScript is needed)
    #
    # - axiom.ui.web:side_panel   {"id", "title", "render": callable(session) -> str
    #                              | "text": str, "order": int}
    # - axiom.ui.web:action_button {"id", "label", "on_click": callable(session) -> str | None,
    #                              "order": int}
    # - axiom.ui.web:settings_tab {"id", "title", "fields": [{"key", "label",
    #                              "type": "text" | "number" | "bool", "default"}]}
    #   (values stored in the contributing mod's settings, ctx.config)
    # `title` and `label` may be functions without argument: the language changes while the game runs.
    # A contribution that raises or is malformed disables its mod (§6.1).
    # ------------------------------------------------------------------
    def _entries(self, slot: str) -> list[tuple[str, dict[str, Any]]]:
        if self._ctx is None:
            return []
        out: list[tuple[str, dict[str, Any], int]] = []
        for mod_id, contrib in self._ctx.get_slot_entries(slot):
            if not isinstance(contrib, dict) or not contrib.get("id"):
                self._ctx.report_fault(mod_id, f"slot '{slot}'", ValueError(
                    f"expected a dict with an 'id', got {contrib!r}"))
                continue
            try:
                order_val = int(contrib.get("order", 0) or 0)
            except (TypeError, ValueError) as err:
                self._ctx.report_fault(mod_id, f"slot '{slot}'", ValueError(
                    f"invalid 'order' value {contrib.get('order')!r}: {err}"))
                continue
            out.append((mod_id, contrib, order_val))
        out.sort(key=lambda e: e[2])
        return [(mod_id, contrib) for mod_id, contrib, _ in out]

    def _call(self, mod_id: str, slot: str, func: Any, *args: Any) -> tuple[bool, Any]:
        try:
            return True, func(*args)
        except (Exception, SystemExit) as err:
            self._ctx.report_fault(mod_id, f"slot '{slot}'", err)
            return False, None

    def _words(self, mod_id: str, slot: str, c: dict[str, Any], key: str) -> tuple[bool, str]:
        """A title or a label: a text, or a function called each time it is shown (language of the player)."""
        said = c.get(key, c["id"])
        return self._call(mod_id, slot, lambda: str(said())) if callable(said) else (True, str(said))

    def get_side_panels(self) -> list[dict[str, Any]]:
        """Side panels contributed by other mods (declarations, not rendered)."""
        return [c for _m, c in self._entries("axiom.ui.web:side_panel")]

    def render_side_panels(self, session: Any) -> list[dict[str, str]]:
        """[{id, title, text}] for the current session."""
        slot = "axiom.ui.web:side_panel"
        panels = []
        for mod_id, c in self._entries(slot):
            text = c.get("text", "")
            if callable(c.get("render")):
                ok, text = self._call(mod_id, slot, lambda c=c: str(c["render"](session) or ""))
                if not ok:
                    continue
            ok, title = self._words(mod_id, slot, c, "title")
            if ok:
                panels.append({"id": str(c["id"]), "title": title, "text": str(text or "")})
        return panels

    def get_action_buttons(self) -> list[dict[str, str]]:
        """[{id, label}] of the contributed action buttons."""
        slot = "axiom.ui.web:action_button"
        shown = [(c, self._words(mod_id, slot, c, "label")) for mod_id, c in self._entries(slot)]
        return [{"id": str(c["id"]), "label": words} for c, (ok, words) in shown if ok]

    def run_action(self, action_id: str, session: Any) -> str:
        """Run a contributed action button; returns the message to show."""
        slot = "axiom.ui.web:action_button"
        for mod_id, c in self._entries(slot):
            if str(c["id"]) == action_id and callable(c.get("on_click")):
                ok, msg = self._call(mod_id, slot, c["on_click"], session)
                if not ok:
                    raise RuntimeError(f"Action '{action_id}' failed; mod '{mod_id}' was disabled.")
                return str(msg or "")
        raise KeyError(action_id)

    def get_settings_tabs(self, config: Any = None) -> list[dict[str, Any]]:
        """[{id, title, mod_id, fields: [{key, label, type, value}]}] with the stored values."""
        slot = "axiom.ui.web:settings_tab"
        tabs = []
        for mod_id, c in self._entries(slot):
            ok, tab = self._call(mod_id, slot, self._settings_tab, mod_id, c, config)
            if ok:
                tabs.append(tab)
        return tabs

    @staticmethod
    def _settings_tab(mod_id: str, c: dict[str, Any], config: Any) -> dict[str, Any]:
        stored = {}
        if config is not None and isinstance(getattr(config, "mod_settings", None), dict):
            stored = config.mod_settings.get(mod_id, {}) or {}
        fields = []
        for f in c.get("fields", []) or []:
            if not isinstance(f, dict) or not f.get("key"):
                continue
            ftype = f.get("type", "text")
            if ftype not in ("text", "number", "bool"):
                ftype = "text"
            fields.append({
                "key": str(f["key"]),
                "label": str(f.get("label", f["key"])),
                "type": ftype,
                "value": stored.get(f["key"], f.get("default")),
            })
        tab = {"id": str(c["id"]), "title": str(c.get("title", c["id"])), "mod_id": mod_id, "fields": fields}
        json.dumps(tab, allow_nan=False)  # a page cannot read NaN or an object
        return tab

    def save_settings(self, tab_id: str, values: dict[str, Any], config: Any) -> None:
        """Store the values of a contributed settings tab in its mod's settings."""
        for tab in self.get_settings_tabs(config):
            if tab["id"] != tab_id:
                continue
            section = config.mod_settings.setdefault(tab["mod_id"], {})
            for f in tab["fields"]:
                if f["key"] not in values:
                    continue
                v = values[f["key"]]
                if f["type"] == "number":
                    if v is None or str(v).strip() == "":
                        v = None
                    else:
                        s_val = str(v).strip()
                        try:
                            f_val = float(s_val)
                            v = int(f_val) if f_val.is_integer() and "." not in s_val and "e" not in s_val.lower() else f_val
                            if not math.isfinite(f_val):
                                raise ValueError
                        except (ValueError, TypeError):
                            raise ValueError(f"Invalid numeric value for '{f['key']}': {v!r}")
                elif f["type"] == "bool":
                    v = bool(v)
                else:
                    v = str(v)
                section[f["key"]] = v
            return
        raise KeyError(tab_id)

    def start_server(self, port: int = 8000, background: bool = True) -> Any:
        """Launch the web UI HTTP server."""
        # Imported on demand: a game in the terminal or on the desktop does not need it.
        from mods.axiom.ui.web import server as web

        server = web.ThreadingHTTPServer(("127.0.0.1", port), web.AxiomWebHandler)
        self._server = server

        if background:
            # Jobs owned by the mod (D11): disabling the mod stops the server.
            thread = self._ctx.spawn_job(server.serve_forever, name="axiom.ui.web:server")
            self._ctx.spawn_job(self._stop_on_cleanup, server, name="axiom.ui.web:stopper")
            self._server_thread = thread
            logger.info("Web UI server running in background on http://127.0.0.1:%d", port)
            return server
        else:
            logger.info("Web UI server starting synchronously on http://127.0.0.1:%d", port)
            server.serve_forever()
            return server

    def run(self, port: int = 8000) -> int:
        """Serve the interface until Ctrl+C, and open it in the browser."""
        from mods.axiom.ui.web import server as web

        self._server = server = web.ThreadingHTTPServer(("127.0.0.1", port), web.AxiomWebHandler)
        url = f"http://127.0.0.1:{port}/"
        print("================================================================")
        print(f" Axiom AI Web Server running on: {url}")
        print(" Close this terminal (Ctrl+C) to stop the server.")
        print("================================================================")
        threading.Thread(target=lambda: webbrowser.open(url), daemon=True).start()
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            print("\nShutting down server...")
        finally:
            server.server_close()
            self._server = None
        return 0

    def _stop_on_cleanup(self, server: Any) -> None:
        self._ctx.stop_event.wait()
        if self._server is server:
            self.stop_server()

    def stop_server(self) -> None:
        """Shut down the HTTP server if running."""
        if self._server:
            try:
                self._server.shutdown()
                self._server.server_close()
                logger.info("Web UI server stopped.")
            except Exception as err:
                logger.error("Error stopping web UI server: %s", err)
            finally:
                self._server = None
                self._server_thread = None


def init(ctx: ModContext) -> None:
    """Mod entry point."""
    service = WebUIService(ctx)
    ctx.register_service("web_ui", service)
    logger.info("Mod 'axiom.ui.web' initialized successfully.")
