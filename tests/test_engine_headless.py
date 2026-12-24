"""
tests/test_engine_headless.py

Test de garde de la frontière moteur/app : importer le package moteur `axiom`
ne doit JAMAIS charger Qt (PySide6).

C'est l'invariant central de l'extraction (Pilier 1) : `axiom/` est headless et
ne dépend que de stdlib + libs moteur (LLM, chromadb…), jamais de `ui/` ni
`workers/`. Un import retour accidentel (`axiom` -> `ui`/`workers` -> PySide6)
casserait le CLI, les tests headless et la future distribution.

On vérifie dans un interpréteur frais (sous-process) : si un autre test du même
process a déjà chargé PySide6, `sys.modules` serait pollué et le test perdrait
son sens.
"""

import subprocess
import sys
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parent.parent

# Modules moteur représentatifs : la façade publique, la boucle de tour, le
# Chronicler, les backends et le CLI. Si l'un d'eux tire Qt, le test échoue.
_ENGINE_IMPORTS = (
    "import axiom",
    "from axiom import Session, Universe",
    "import axiom.session, axiom.turn_contract, axiom.rules",
    "import axiom.events, axiom.checkpoint, axiom.memory",
    "import axiom.config, axiom.prompts, axiom.db_helpers",
    "import axiom.backends.base, axiom.backends.gemini",
    "import axiom.cli.main, axiom.cli.play",
)


def test_importing_engine_does_not_load_qt():
    """`import axiom` (+ ses sous-modules) ne doit pas charger PySide6."""
    script = (
        "import sys\n"
        + "\n".join(_ENGINE_IMPORTS)
        + "\n"
        "qt = sorted(m for m in sys.modules if m.split('.')[0] in ('PySide6', 'PyQt5', 'PyQt6', 'shiboken6'))\n"
        "assert not qt, 'Le moteur a chargé Qt : ' + ', '.join(qt)\n"
        "print('OK headless')\n"
    )
    result = subprocess.run(
        [sys.executable, "-c", script],
        cwd=str(_REPO_ROOT),
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert result.returncode == 0, (
        "Frontière moteur/app violée : importer `axiom` charge Qt "
        "(import retour axiom -> ui/workers ?).\n"
        f"--- stdout ---\n{result.stdout}\n--- stderr ---\n{result.stderr}"
    )
    assert "OK headless" in result.stdout


def test_engine_has_no_forbidden_imports():
    """Vérifie via export_engine.check_headless qu'aucun import interdit (Qt, ui, workers, mods, etc.) n'existe dans axiom/."""
    import export_engine
    violations = export_engine.check_headless(export_engine.ENGINE_DIR)
    assert not violations, f"Forbidden imports found in engine: {violations}"



def test_kernel_holds_no_feature_data_logic():
    """The moved features own their data, tables included: the kernel never queries the tables of inventory, modifiers, living memory or time
    (audit 2026-10-03: saves.py had copies of the inventory/modifier/time code), and
    names no feature module."""
    import re

    engine = _REPO_ROOT / "axiom"
    query = re.compile(
        r"\b(FROM|INTO|UPDATE|JOIN)\s+(Item_Instances|Inventory_Snapshots|Items_Inventory|"
        r"Active_Modifiers|Modifier_Snapshots|Observations|Mental_Models|Facts|Timeline)\b"
    )
    offenders = []
    for path in engine.rglob("*.py"):
        rel = path.relative_to(_REPO_ROOT).as_posix()
        if rel.startswith("axiom/testing/"):
            continue
        for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if query.search(line):
                offenders.append(f"{rel}:{n}: {line.strip()}")
    assert not offenders, "Feature SQL left in the kernel:\n" + "\n".join(offenders)


def test_kernel_holds_no_turn():
    """The turn is a mod (DOC §4.2, D1): the kernel neither arbitrates, nor assembles the
    narration prompt, nor asks which pipeline is installed to regenerate a variant."""
    engine = _REPO_ROOT / "axiom"
    assert not (engine / "arbitrator.py").exists()
    moved = (
        "class ArbitratorEngine", "class TurnContext", "def build_narrative_prompt",
        "NARRATIVE_TOOL_CALL_SCHEMA", "axiom.arbitrator", "NARRATOR RULES", "hero_decision_prompt",
    )
    offenders = [
        f"{path.relative_to(_REPO_ROOT)}: {name}"
        for path in engine.rglob("*.py")
        for name in moved
        if name in path.read_text(encoding="utf-8")
    ]
    assert not offenders, "Turn code left in the kernel:\n" + "\n".join(offenders)


def test_kernel_loader_names_no_mod_and_no_role():
    """D2 / TICKET-128: fallbacks are declared in mod.toml (`fallback_for`)."""
    kernel = _REPO_ROOT / "axiom" / "kernel"
    offenders = [
        f"{path.name}: {name}"
        for path in kernel.rglob("*.py")
        for name in ("minimal_chat", "turn_pipeline")
        if name in path.read_text(encoding="utf-8")
    ]
    assert not offenders, offenders


def test_kernel_package_is_neutral():
    """DOC §4.1 (K12): `axiom/kernel/` knows neither the LLMs, nor role-playing, and meets the
    application's configuration in one place only."""
    import dataclasses
    import re

    from axiom.kernel.step_context import KernelStepContext

    imports = re.compile(r"^\s*(?:from|import)\s+axiom\.(\w+)", re.MULTILINE)
    neutral = {"kernel", "errors", "logger", "paths", "fsutil", "schema", "storage_registry"}
    offenders = {}
    for path in (_REPO_ROOT / "axiom" / "kernel").glob("*.py"):
        used = set(imports.findall(path.read_text(encoding="utf-8"))) - neutral
        if used:
            offenders[path.name] = used
    assert not offenders
    fields = {f.name for f in dataclasses.fields(KernelStepContext)}
    assert not {f for f in fields if re.search("llm|hero|mode|intent|temperature|memory", f)}
