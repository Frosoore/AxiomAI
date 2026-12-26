"""Tests du packaging pip du moteur (étape feature-packaging-pip).

Couvre : `axiom.__version__` + `axiom.help`, le pyproject racine (n'emballe que
axiom/), et l'utilitaire export_engine.py (bump, export, garde headless).
"""

import os
import re
import subprocess
import sys
import tomllib
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import pytest

import axiom
import export_engine


# ---------------------------------------------------------------- axiom.help

def test_version_is_semver_literal():
    assert re.fullmatch(r"\d+\.\d+\.\d+((a|b|rc)\d+)?", axiom.__version__)


def test_the_version_as_people_say_it(monkeypatch):
    for version, said in (("1.0.0b1", "1.0 beta"), ("1.0.0b2", "1.0 beta 2"), ("1.2.3", "1.2.3")):
        monkeypatch.setattr(axiom, "__version__", version)
        assert axiom.version_name() == said


def test_help_repr_is_the_guide():
    text = repr(axiom.help)
    assert "Session" in text
    assert "take_turn" in text
    assert axiom.__version__ in text


def test_help_is_callable_and_prints(capsys):
    axiom.help()
    out = capsys.readouterr().out
    assert "Session" in out
    assert out.strip() == repr(axiom.help).strip()


def test_help_not_exported_by_star_import():
    # `from axiom import *` ne doit pas masquer le help() natif.
    assert "help" not in axiom.__all__


# ------------------------------------------------------------- pyproject.toml

def test_pyproject_packages_only_axiom():
    data = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert data["project"]["name"] == "axiomai-engine"
    include = data["tool"]["setuptools"]["packages"]["find"]["include"]
    assert include == ["axiom*"]
    # Le moteur reste zéro Qt : PySide6 ne doit jamais être une dépendance.
    assert not any("PySide" in dep for dep in data["project"]["dependencies"])
    assert data["project"]["scripts"]["axiom"] == "axiom.cli.main:main"


def test_pyproject_version_is_dynamic_from_init():
    data = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert "version" in data["project"]["dynamic"]
    assert data["tool"]["setuptools"]["dynamic"]["version"]["attr"] == "axiom.__version__"


# ------------------------------------------------------------ export_engine

def test_bump_version_parts():
    assert export_engine.bump_version("1.2.3", "patch") == "1.2.4"
    assert export_engine.bump_version("1.2.3", "minor") == "1.3.0"
    assert export_engine.bump_version("1.2.3", "major") == "2.0.0"


def test_bump_version_of_a_beta():
    assert export_engine.bump_version("1.0.0b1", "beta") == "1.0.0b2"
    assert export_engine.bump_version("1.0.0b2", "major") == "1.0.0"
    with pytest.raises(SystemExit):
        export_engine.bump_version("1.0.0", "beta")


def test_read_version_matches_package():
    assert export_engine.read_version() == axiom.__version__


def test_write_version_preserves_surrounding_lines(tmp_path, monkeypatch):
    fake_init = tmp_path / "__init__.py"
    original = '"""doc"""\n\n__version__ = "1.0.0"\n\n# commentaire suivant\n'
    fake_init.write_text(original, encoding="utf-8")
    monkeypatch.setattr(export_engine, "INIT_FILE", fake_init)

    assert export_engine.write_version("1.0.1") == "1.0.1"
    # Seule la version change — la ligne vide et le commentaire restent intacts.
    assert fake_init.read_text(encoding="utf-8") == original.replace("1.0.0", "1.0.1")


def test_check_headless_engine_is_clean():
    assert export_engine.check_headless(export_engine.ENGINE_DIR) == []


def test_check_headless_detects_app_import(tmp_path):
    bad = tmp_path / "engine"
    bad.mkdir()
    (bad / "leaky.py").write_text("from PySide6.QtCore import QObject\nimport ui\n")
    violations = export_engine.check_headless(bad)
    assert len(violations) == 2
    assert "PySide6" in violations[0]


def test_export_produces_standalone_package(tmp_path):
    dest = tmp_path / "axiomai-engine"
    export_engine.export(dest, axiom.__version__, force=False)

    assert (dest / "axiom" / "__init__.py").exists()
    assert (dest / "axiom" / "cli" / "main.py").exists()
    assert (dest / "pyproject.toml").exists()
    assert (dest / "LICENSE").exists()
    assert (dest / "NOTICE").exists()
    readme = (dest / "README.md").read_text(encoding="utf-8")
    assert axiom.__version__ in readme
    # Rien d'autre que le moteur : pas d'app, pas de caches.
    assert not (dest / "ui").exists()
    assert not list(dest.rglob("__pycache__"))
    assert not list(dest.rglob("*.pyc"))


_PLAY = """
import sys
import axiom
from axiom.backends.base import LLMBackend, LLMResponse
from axiom.config import load_config
from axiom.db_helpers import create_new_save
from axiom.kernel.loader import get_kernel_registry, get_load_state
from axiom.schema import create_universe_db
from axiom.session import resolve_llm_backend

class Fake(LLMBackend):
    def complete(self, messages, **kw):
        return LLMResponse(narrative_text="The door opens.", tool_call=None, finish_reason="stop")
    def stream_tokens(self, messages, **kw):
        yield "The door opens."
    def is_available(self):
        return True

create_universe_db("u.db")
session = axiom.Session("u.db", create_new_save("u.db", "Alice", "Normal"), llm=Fake())
print("TEXT", session.take_turn("I push the door.").narrative_text)
print("LLM", type(resolve_llm_backend(load_config())).__name__)
print("MODS", *sorted(m for m, s in get_load_state(get_kernel_registry()).statuses.items() if s.is_loaded))
print("QT", any(m.startswith("PySide6") for m in sys.modules), axiom.__file__)
"""


def test_the_exported_package_plays_a_turn_alone(tmp_path):
    dest = tmp_path / "pkg"
    export_engine.export(dest, axiom.__version__, force=False)
    assert not list((dest / "axiom" / "bundled_mods").rglob("ui"))  # Qt screens
    env = {k: v for k, v in os.environ.items() if not k.startswith(("AXIOM_", "XDG_"))}
    env.update(PYTHONPATH=str(dest), HOME=str(tmp_path), PYTHONDONTWRITEBYTECODE="1")
    done = subprocess.run([sys.executable, "-c", _PLAY], cwd=tmp_path, env=env, capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stderr
    lines = dict(line.split(" ", 1) for line in done.stdout.splitlines() if " " in line)
    assert lines["TEXT"] == "The door opens."
    assert lines["LLM"].endswith("Client")
    assert lines["MODS"].split() == sorted(export_engine.BUNDLED_MODS)
    assert lines["QT"] == f"False {dest / 'axiom' / '__init__.py'}"


def test_export_refuses_existing_dir_without_force(tmp_path):
    dest = tmp_path / "axiomai-engine"
    dest.mkdir()
    (dest / "important.txt").write_text("ne pas écraser")
    try:
        export_engine.export(dest, "0.0.0", force=False)
    except SystemExit as exc:
        assert "--force" in str(exc.code)
    else:
        raise AssertionError("export aurait dû refuser d'écraser le dossier")


def test_export_force_refuses_non_export_dir(tmp_path):
    # --force n'écrase QUE ce qui ressemble à un export précédent.
    dest = tmp_path / "mes-photos"
    dest.mkdir()
    (dest / "vacances.jpg").write_text("précieux")
    try:
        export_engine.export(dest, "0.0.0", force=True)
    except SystemExit as exc:
        assert "refuse" in str(exc.code)
    else:
        raise AssertionError("export --force aurait dû refuser un dossier inconnu")


def test_export_force_overwrites_previous_export(tmp_path):
    dest = tmp_path / "axiomai-engine"
    export_engine.export(dest, "0.0.0", force=False)
    export_engine.export(dest, "0.0.0", force=True)  # ne doit pas lever
    assert (dest / "axiom" / "__init__.py").exists()
