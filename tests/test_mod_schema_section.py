"""`[schema]` of mod.toml: version and upgrade of a mod's save data (TICKET-113)."""

from __future__ import annotations

import pytest

from axiom.kernel.loader import ModLoadError, load_mod_from_dir
from axiom.kernel.manifest import ManifestError, parse_manifest_string
from axiom.kernel.registry import KernelRegistry
from axiom.kernel.tester import test_mod as check_mod
from axiom.schema import create_universe_db, get_connection
from axiom.storage_registry import apply_registered_mod_migrations, get_registered_mod_migrations

_TOML = '[mod]\nid = "schema.demo"\nversion = "1.0.0"\naxiom_api = 1\nname = "T"\n'
_MIGRATE = """
def migrate(conn, from_version):
    if from_version == 0:
        conn.execute("CREATE TABLE Demo (a)")
    if from_version == 1:
        conn.execute("ALTER TABLE Demo ADD COLUMN b")
"""


def _mod(tmp_path, schema, main="def init(ctx):\n    pass\n"):
    root = tmp_path / "schema.demo"
    root.mkdir(exist_ok=True)
    (root / "mod.toml").write_text(_TOML + schema, encoding="utf-8")
    (root / "main.py").write_text(main, encoding="utf-8")
    (root / "tables.py").write_text(_MIGRATE, encoding="utf-8")
    return root


def _columns(db):
    with get_connection(db) as conn:
        return [r[1] for r in conn.execute("PRAGMA table_info(Demo);")]


def test_a_save_is_upgraded_step_by_step(tmp_path):
    db = str(tmp_path / "u.db")
    create_universe_db(db)
    for version, columns in ((1, ["a"]), (2, ["a", "b"])):
        root = _mod(tmp_path, f'[schema]\nversion = {version}\nmigrate = "tables:migrate"\n')
        _, ctx, _ = load_mod_from_dir(root, KernelRegistry(activate=False))
        try:
            apply_registered_mod_migrations(db)
            apply_registered_mod_migrations(db)
            assert _columns(db) == columns
        finally:
            ctx.cleanup()
    assert "schema.demo" not in [e.mod_id for e in get_registered_mod_migrations()]


def test_a_declared_version_must_be_real(tmp_path):
    root = _mod(tmp_path, "[schema]\nversion = 1\n")
    with pytest.raises(ModLoadError, match="no migration"):
        load_mod_from_dir(root, KernelRegistry(activate=False))
    by_code = "def init(ctx):\n    ctx.register_migrations(1, {0: lambda conn: None})\n"
    root = _mod(tmp_path, "[schema]\nversion = 2\n", by_code)
    with pytest.raises(ModLoadError, match="registered version 1"):
        load_mod_from_dir(root, KernelRegistry(activate=False))
    root = _mod(tmp_path, "[schema]\nversion = 1\n", by_code)
    load_mod_from_dir(root, KernelRegistry(activate=False))[1].cleanup()


@pytest.mark.parametrize("section", [
    "version = 0", 'version = "1"', "", "version = true", "version = 1\nmigrate = 'tables'", "version = 1\nfoo = 1",
])
def test_invalid_sections(section):
    if not section:
        assert parse_manifest_string(_TOML + "[schema]\n").schema_version == 0
        return
    with pytest.raises(ManifestError, match="schema"):
        parse_manifest_string(_TOML + "[schema]\n" + section)


def test_axiom_mod_test_checks_it(tmp_path):
    root = _mod(tmp_path, '[schema]\nversion = 1\nmigrate = "tables:nothing"\n')
    assert "tables:nothing" in str(check_mod(root))
