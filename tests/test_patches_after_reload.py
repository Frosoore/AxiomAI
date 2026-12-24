"""Reloading a mod keeps the patches the other mods put on its functions (TICKET-147)."""

from __future__ import annotations

import importlib

import pytest

from axiom.kernel.dev import reload_mod_instance
from axiom.kernel.patcher import (
    PatchingDuringStepError,
    add_patch_fault_listener,
    get_active_patches,
    remove_patch_fault_listener,
    step_patch_freeze,
)
from axiom.kernel.context import ModContext
from axiom.kernel.registry import KernelRegistry

_TOML = '[mod]\nid = "{0}"\nversion = "1.0.0"\naxiom_api = 1\nname = "T"\n'
_CODE = "class Shop:\n    def price(self):\n        return {0}\n"


def test_patch_survives_a_reload_or_is_reported(tmp_path):
    target_dir = tmp_path / "reload.target"
    target_dir.mkdir()
    (target_dir / "mod.toml").write_text(_TOML.format("reload.target"), encoding="utf-8")
    (target_dir / "main.py").write_text("def init(ctx):\n    pass\n", encoding="utf-8")
    shop = target_dir / "shop.py"
    shop.write_text(_CODE.format(10), encoding="utf-8")
    registry = KernelRegistry(activate=False)

    def price():
        return importlib.import_module("mods.reload.target.shop").Shop().price()

    def reload(ctx):
        importlib.invalidate_caches()
        return reload_mod_instance(target_dir, registry, ctx)[1]

    ctx = reload(None)
    discount = ModContext("reload.discount", registry)
    faults: list = []
    listener = lambda mod_id, reason: faults.append((mod_id, reason))  # noqa: E731
    add_patch_fault_listener(listener)
    try:
        discount.patch("mods.reload.target.shop:Shop.price", "around", lambda original, self: original(self) - 1)
        assert price() == 9
        shop.write_text(_CODE.format(2000), encoding="utf-8")  # other size: never a stale .pyc
        ctx = reload(ctx)
        assert price() == 1999
        assert [p.mod_id for p in get_active_patches("mods.reload.target.shop:Shop.price")] == ["reload.discount"]

        shop.write_text("# the function is gone\n", encoding="utf-8")
        ctx = reload(ctx)
        assert not get_active_patches("mods.reload.target.shop:Shop.price")
        assert faults and faults[0][0] == "reload.discount" and "Shop.price" in faults[0][1]
    finally:
        remove_patch_fault_listener(listener)
        discount.cleanup()
        ctx.cleanup()


def test_a_patchable_function_too(tmp_path):
    root = tmp_path / "reload.marked"
    root.mkdir()
    (root / "mod.toml").write_text(_TOML.format("reload.marked"), encoding="utf-8")
    (root / "main.py").write_text("def init(ctx):\n    pass\n", encoding="utf-8")
    target = "mods.reload.marked.shop:price"
    marked = f"from axiom.kernel.patcher import patchable\n\n@patchable({target!r})\ndef price():\n    return {{0}}\n"
    (root / "shop.py").write_text(marked.format(10), encoding="utf-8")
    registry = KernelRegistry(activate=False)
    ctx = reload_mod_instance(root, registry)[1]
    importlib.import_module("mods.reload.marked.shop")
    discount = ModContext("reload.discount", registry)
    try:
        discount.patch(target, "around", lambda original: original() - 1)
        for source, expected in ((marked.format(2000), 1999), ("def price():\n    return 300000\n", 299999)):
            (root / "shop.py").write_text(source, encoding="utf-8")
            importlib.invalidate_caches()
            ctx = reload_mod_instance(root, registry, ctx)[1]
            assert importlib.import_module("mods.reload.marked.shop").price() == expected
        (root / "shop.py").write_text("# gone\n", encoding="utf-8")
        ctx = reload_mod_instance(root, registry, ctx)[1]
        assert not get_active_patches(target)

        with step_patch_freeze(), pytest.raises(PatchingDuringStepError):
            reload_mod_instance(root, registry, ctx)
    finally:
        discount.cleanup()
        ctx.cleanup()
