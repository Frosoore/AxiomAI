"""axiom.cli.setup_cmd: `axiom setup`, choose the AI that tells the story, in the terminal.

Writes the same settings file as the windows of the application.
"""

from __future__ import annotations

import argparse
import sys
from getpass import getpass
from typing import Callable

from axiom.config import OPENAI_COMPAT_PROVIDERS, SERVICE_NAMES, AppConfig, load_config, save_config

_LOCAL_CHOICES: tuple[tuple[str, str], ...] = (
    ("Ollama, on this computer (free; https://ollama.com)", "http://localhost:11434/v1"),
    ("LM Studio, llama.cpp or another program on this computer (free)", "http://localhost:1234/v1"),
)


def run_setup(args: argparse.Namespace | None = None) -> int:
    if not sys.stdin.isatty():
        from axiom import paths
        print(f"This command asks questions: run it in a terminal, or edit {paths.get_settings_file()}.", file=sys.stderr)
        return 1
    try:
        return 0 if choose_ai() else 1
    except (EOFError, KeyboardInterrupt):
        print("\nNothing was changed.")
        return 1


def choose_ai(
    ask: Callable[[str], str] = input,
    ask_secret: Callable[[str], str] = getpass,
    say: Callable[[str], None] = print,
) -> bool:
    """Ask for the AI, its key and its model, try it, save. False if nothing was saved."""
    services = list(SERVICE_NAMES)
    cfg = load_config()
    say("Which AI will tell the story?")
    for n, (label, _url) in enumerate(_LOCAL_CHOICES, 1):
        say(f"  {n}. {label}")
    for n, service in enumerate(services, len(_LOCAL_CHOICES) + 1):
        say(f"  {n}. {SERVICE_NAMES[service]}, online (needs an API key)")
    while True:
        answer = ask("Your choice [1]: ").strip() or "1"
        if answer.isdigit() and 1 <= int(answer) <= len(_LOCAL_CHOICES) + len(services):
            break
        say("Type one of the numbers above.")
    choice = int(answer) - 1
    if choice < len(_LOCAL_CHOICES):
        _ask_local(cfg, _LOCAL_CHOICES[choice][1], ask, say)
    else:
        _ask_online(cfg, services[choice - len(_LOCAL_CHOICES)], ask, ask_secret)

    say("Trying it...")
    problem = _problem(cfg)
    if problem:
        say(f"\n{problem}\n")
        if not ask("Keep these settings anyway? [y/N]: ").strip().lower().startswith("y"):
            say("Nothing was changed.")
            return False
    else:
        say("The AI answers: you can play.")
    save_config(cfg)
    say("Saved. Change it at any time: axiom setup\n")
    return True


def _ask_local(cfg: AppConfig, url: str, ask: Callable[[str], str], say: Callable[[str], None]) -> None:
    from axiom.backends.universal import UniversalClient

    cfg.llm_backend = "universal"
    cfg.universal_base_url = ask(f"Address [{url}]: ").strip() or url
    models = UniversalClient(cfg.universal_base_url, cfg.universal_api_key, "").list_models()
    if models:
        say("Models found: " + ", ".join(models[:20]))
    default = cfg.universal_model
    if models and default not in models and f"{default}:latest" not in models:
        default = models[0]
    cfg.universal_model = ask(f"Model [{default}]: ").strip() or default


def _ask_online(
    cfg: AppConfig, service: str, ask: Callable[[str], str], ask_secret: Callable[[str], str]
) -> None:
    if service == "gemini":
        key_field, model_field = "gemini_api_key", "gemini_model"
    else:
        _url, key_field, model_field, _stops = OPENAI_COMPAT_PROVIDERS[service]
    cfg.llm_backend = service
    known = getattr(cfg, key_field)
    hint = " [keep the one already saved]" if known else ""
    setattr(cfg, key_field, ask_secret(f"API key of {SERVICE_NAMES[service]} (hidden while you type){hint}: ").strip() or known)
    model = getattr(cfg, model_field)
    setattr(cfg, model_field, ask(f"Model [{model}]: ").strip() or model)


def _problem(cfg: AppConfig) -> str:
    from axiom.kernel.loader import get_kernel_registry
    from axiom.session import resolve_llm_backend
    try:
        get_kernel_registry(cfg)
        return resolve_llm_backend(cfg).problem()
    except Exception as exc:
        return str(exc)
