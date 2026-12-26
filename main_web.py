#!/usr/bin/env python3
"""
main_web.py

Starts Axiom AI in the browser: `python3 main_web.py [port] [--safe-mode]`.

Only a launcher. The web interface itself (server and pages) is the mod
`mods/axiom.ui.web/`; this file loads the mods and hands over to it.
"""

import sys
from pathlib import Path

# Ensure the project root is on sys.path so all packages resolve correctly.
sys.path.insert(0, str(Path(__file__).resolve().parent))

from axiom.logger import logger


def run_server(port: int = 8000) -> int:
    """Load the mods and run the web interface until it is stopped (1 if unavailable)."""
    from axiom.config import load_config
    from axiom.kernel.loader import get_kernel_registry, interface_unavailable_message

    # Match Qt startup provisioning (bundled universes) safely
    try:
        from core.bundled_universes import install_bundled_universes
        install_bundled_universes()
    except Exception:
        logger.debug("Web server bundled universes install skipped", exc_info=True)

    # The process modpack: bootstrapped once, shared by every Session (D-4). The web
    # interface is a mod: it starts only if it really loaded, turn pipeline included.
    registry = get_kernel_registry(load_config())
    err_msg = interface_unavailable_message("axiom.ui.web")
    if err_msg is not None:
        logger.error(err_msg)
        print(f"\n[Axiom AI] ERROR: {err_msg}\n", file=sys.stderr)
        return 1
    try:
        return registry.get_service("web_ui").run(port)
    except OSError as exc:
        print(f"\n[Axiom AI] The port {port} cannot be used: {exc.strerror or exc}.\n"
              f"Axiom AI may already be running: open http://127.0.0.1:{port}/ in your browser.\n"
              f"Otherwise choose another port, for example: python3 main_web.py {port + 10}\n", file=sys.stderr)
        return 1


def main() -> int:
    if "--safe-mode" in sys.argv:
        from axiom.kernel.loader import set_safe_mode
        set_safe_mode(True)
        print("Axiom AI Safe Mode active: interface + providers + minimal chat only.")
    port = next((int(arg) for arg in sys.argv[1:] if arg.isdigit()), 8000)
    return run_server(port)


if __name__ == "__main__":
    sys.exit(main())
