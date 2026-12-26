"""tests/test_backup_manager.py

TICKET-028 (cosmétique) : `create_auto_backup` produit des backups en UN seul
fichier (WAL vidé avant copie, pas de sidecars -wal/-shm), et absorbe les
sidecars laissés par les anciens backups dans `auto_backups/`.
"""

from __future__ import annotations

import shutil
import sqlite3
from pathlib import Path

from axiom.backup import create_auto_backup


def _open_wal_db(path: Path) -> sqlite3.Connection:
    """Une base WAL avec une écriture encore dans les sidecars.

    La connexion est laissée OUVERTE par l'appelant : fermer la dernière
    connexion checkpointerait et supprimerait le -wal.
    """
    conn = sqlite3.connect(str(path))
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("CREATE TABLE t (x INTEGER);")
    conn.execute("INSERT INTO t VALUES (42);")
    conn.commit()
    return conn


def test_backup_en_un_seul_fichier(tmp_path: Path):
    db = tmp_path / "demo.db"
    conn = _open_wal_db(db)
    try:
        assert db.with_name(db.name + "-wal").exists()

        backup = create_auto_backup(str(db), "test")
        assert backup is not None
        backup = Path(backup)
        assert backup.exists()
        assert not Path(str(backup) + "-wal").exists()
        assert not Path(str(backup) + "-shm").exists()

        # Le backup contient bien la donnée qui n'était que dans le WAL.
        with sqlite3.connect(str(backup)) as check:
            assert check.execute("SELECT x FROM t;").fetchone() == (42,)
    finally:
        conn.close()


def test_absorbe_les_sidecars_historiques(tmp_path: Path):
    db = tmp_path / "demo.db"
    conn = _open_wal_db(db)

    # Simule un ancien backup en trois fichiers (copie brute, donnée dans le WAL).
    backup_dir = tmp_path / "auto_backups"
    backup_dir.mkdir()
    old_main = backup_dir / "20250101_000000_old_demo.db"
    shutil.copy2(db, old_main)
    for suffix in ("-wal", "-shm"):
        sidecar = db.with_name(db.name + suffix)
        if sidecar.exists():
            shutil.copy2(sidecar, backup_dir / (old_main.name + suffix))
    conn.close()
    # Sidecar orphelin (base principale disparue).
    (backup_dir / "ghost.db-shm").write_bytes(b"")
    assert any(backup_dir.glob("*.db-wal"))

    create_auto_backup(str(db), "test")

    assert not any(backup_dir.glob("*.db-wal"))
    assert not any(backup_dir.glob("*.db-shm"))
    # L'ancien backup absorbé reste lisible, donnée du WAL incluse.
    with sqlite3.connect(str(old_main)) as check:
        assert check.execute("SELECT x FROM t;").fetchone() == (42,)


def test_source_introuvable(tmp_path: Path):
    assert create_auto_backup(str(tmp_path / "nope.db"), "test") is None


def test_command_line_rewind_makes_a_backup(tmp_path, capsys):
    """TICKET-120: only Qt and the web used to back a save up before a rewind."""
    from axiom.checkpoint import CheckpointManager
    from axiom.db_helpers import create_new_save
    from axiom.schema import create_universe_db

    db = str(tmp_path / "u.db")
    create_universe_db(db)
    save_id = create_new_save(db, "Aria", "Normal")
    CheckpointManager(db).rewind(save_id, 0)
    assert list((tmp_path / "auto_backups").glob("*rewind_to_turn_0*"))
    CheckpointManager(db).rewind(save_id, 0, backup=False)
    assert len(list((tmp_path / "auto_backups").glob("*.db"))) == 1


def test_two_rewinds_in_a_second_keep_both_copies_and_a_failure_is_told(tmp_path, monkeypatch):
    import axiom.checkpoint as checkpoint
    from axiom.db_helpers import create_new_save
    from axiom.schema import create_universe_db

    db = str(tmp_path / "u.db")
    create_universe_db(db)
    save_id = create_new_save(db, "Aria", "Normal")
    assert len({create_auto_backup(db, "rewind") for _ in range(3)}) == 3
    monkeypatch.setattr(checkpoint, "_REWIND_BACKUP", lambda *_: None)
    assert checkpoint.CheckpointManager(db).rewind(save_id, 0)["backup_failed"] == 1


def test_seules_les_dernieres_copies_de_retour_en_arriere_restent(tmp_path: Path):
    from axiom.backup import KEPT_REWIND_COPIES

    db = tmp_path / "demo.db"
    _open_wal_db(db).close()
    folder = tmp_path / "auto_backups"
    folder.mkdir()
    old = [folder / f"20250101_0000{n:02d}_rewind_to_turn_{n}_demo.db" for n in range(12)]
    kept = [
        folder / "20240101_000000_rewind_to_turn_3_my_demo.db",  # another database
        folder / "20240101_000000_hardcore_death_demo.db",
        folder / "notes_demo.db",
    ]
    for path in old + kept:
        path.write_bytes(b"")

    new = Path(create_auto_backup(str(db), "rewind_to_turn_4"))

    assert new.exists() and all(p.exists() for p in kept)
    assert [p for p in old if p.exists()] == old[-(KEPT_REWIND_COPIES - 1):]
