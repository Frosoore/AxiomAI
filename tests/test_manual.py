"""The manual (docs/app): its examples work, and it names the buttons as the screens do."""
import json
import re
import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
MANUAL = ROOT / "docs" / "app"
PAGES = sorted(p for p in MANUAL.glob("*.md") if not p.name.startswith("index"))


def write_mods(page: Path, folder: Path) -> list[Path]:
    """The files given on the page: `mod/path` in back quotes, then its block."""
    text = page.read_text(encoding="utf-8")
    files = re.findall(r"^`([\w./]+/[\w./]+\.\w+)`[^\n]*\n\n```\w+\n(.*?)^```", text, re.S | re.M)
    for name, content in files:
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    drawn = {f"{top}/" for top in re.findall(r"^```text\n([\w.]+)/", text, re.M)}
    assert drawn == {name.split("/")[0] + "/" for name, _ in files}
    return [folder / name for name in sorted({name.split("/")[0] for name, _ in files})]


@pytest.mark.parametrize("page", ["create-mods.md", "create-mods.fr.md"])
def test_the_mods_of_the_manual_work(page, tmp_path):
    from axiom.kernel.tester import test_mod as check_mod

    mods = write_mods(MANUAL / page, tmp_path)
    assert len(mods) == 3
    for mod in mods:
        result = check_mod(mod)
        assert result.passed, result.errors


def _labels(lang: str) -> set[str]:
    texts = tomllib.loads((ROOT / "core" / "locales" / f"{lang}.toml").read_text(encoding="utf-8"))
    found = [v for v in texts.values() if isinstance(v, str)]
    for path in ROOT.glob(f"mods/*/locales/{lang}.json"):
        found += [v for v in json.loads(path.read_text(encoding="utf-8")).values() if isinstance(v, str)]
    return {_plain(v) for v in found}


def _plain(text: str) -> str:
    return text.replace("&", "").rstrip("….: ").lower()


@pytest.mark.parametrize("page", PAGES, ids=lambda p: p.name)
def test_the_manual_names_the_buttons_as_the_screens_do(page):
    """Convention of the manual: **a text of the interface**, __any other word in bold__."""
    labels = _labels("fr" if page.name.endswith(".fr.md") else "en")
    text = re.sub(r"```.*?^```", "", page.read_text(encoding="utf-8"), flags=re.S | re.M)
    bold = [re.sub(r"\s+", " ", b) for b in re.findall(r"\*\*([^*]+)\*\*", text)]
    assert [b for b in bold if _plain(b) not in labels] == []


@pytest.mark.parametrize("page", [p for p in PAGES if not p.name.endswith(".fr.md")], ids=lambda p: p.name)
def test_the_two_languages_have_the_same_plan(page):
    def plan(path):
        return [line.split(" ")[0] for line in re.sub(r"```.*?^```", "", path.read_text(encoding="utf-8"),
                                                     flags=re.S | re.M).splitlines() if line.startswith("#")]

    assert plan(page) == plan(page.with_name(page.stem + ".fr.md"))


def test_a_mistake_in_a_mod_is_said_when_axiom_opens(tmp_path):
    """Whoever writes a mod by hand learns what is wrong from the list, not from a game that ignores it."""
    from axiom.config import AppConfig
    from axiom.kernel import bootstrap_all_mods
    from axiom.kernel.loader import discover_mods, reset_kernel_registry, unreadable_mods
    from axiom.kernel.registry import KernelRegistry

    folder = tmp_path / "written"
    cold = next(m for m in write_mods(MANUAL / "create-mods.md", folder) if m.name == "me.bitter_cold")
    stats = cold / "data" / "stats" / "definitions.toml"
    good = stats.read_text(encoding="utf-8")
    stats.write_text(good.replace("description", "descripton"), encoding="utf-8")
    try:
        config = AppConfig()
        registry = bootstrap_all_mods(KernelRegistry(), config, extra_dirs=[folder])
        status = registry.load_state.statuses[cold.name]
        assert status.state == "failed" and "did you mean 'description'" in status.reason

        stats.write_text(good, encoding="utf-8")  # corrected, then opened again
        registry = bootstrap_all_mods(KernelRegistry(), config, extra_dirs=[folder])
        assert registry.load_state.statuses[cold.name].state == "active"

        (cold / "mod.toml").write_text('[mod]\nid = "me.bitter_cold', encoding="utf-8")
        discover_mods([folder])
        assert [name for name, _why in unreadable_mods()] == [cold.name]
    finally:
        reset_kernel_registry()
