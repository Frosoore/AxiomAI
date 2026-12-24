"""mods/axiom.inventory/tables.py

SQL tables of axiom.inventory: created or upgraded by the kernel on every database
(`create` in mod.toml), even while the mod is disabled. Every function is
idempotent and runs on the caller's transaction.
"""

from __future__ import annotations

import sqlite3
import uuid

from axiom.logger import logger

# Legacy flat bag. Kept so old saves can be migrated; new writes go to Item_Instances.
_DDL_ITEMS_INVENTORY = """
CREATE TABLE IF NOT EXISTS Items_Inventory (
    save_id     TEXT NOT NULL,
    entity_id   TEXT NOT NULL,
    item_id     TEXT NOT NULL,
    quantity    INTEGER NOT NULL DEFAULT 1 CHECK(quantity >= 0),
    PRIMARY KEY (save_id, entity_id, item_id),
    FOREIGN KEY (save_id) REFERENCES Saves(save_id) ON DELETE CASCADE,
    FOREIGN KEY (entity_id) REFERENCES Entities(entity_id) ON DELETE CASCADE,
    FOREIGN KEY (item_id) REFERENCES Item_Definitions(item_id) ON DELETE CASCADE
);
"""

# Nested play inventory. holder_kind/holder_id is entity | location | parent instance.
_DDL_ITEM_INSTANCES = """
CREATE TABLE IF NOT EXISTS Item_Instances (
    instance_id  TEXT PRIMARY KEY,
    save_id      TEXT NOT NULL,
    item_id      TEXT NOT NULL,
    quantity     INTEGER NOT NULL DEFAULT 1 CHECK(quantity >= 1),
    holder_kind  TEXT NOT NULL CHECK(holder_kind IN ('entity', 'location', 'instance')),
    holder_id    TEXT NOT NULL,
    FOREIGN KEY (save_id) REFERENCES Saves(save_id) ON DELETE CASCADE,
    FOREIGN KEY (item_id) REFERENCES Item_Definitions(item_id) ON DELETE CASCADE
);
"""

# Per-turn capture of the nested inventory (Item_Instances), so rewind can put
# items back as they were (TICKET-095). Written EVERY turn, even when empty:
# a missing row means "no capture for that turn" (turns played before this
# table existed) → rewind leaves the inventory untouched, not "empty".
_DDL_INVENTORY_SNAPSHOTS = """
CREATE TABLE IF NOT EXISTS Inventory_Snapshots (
    save_id    TEXT NOT NULL,
    turn_id    INTEGER NOT NULL,
    state_json TEXT NOT NULL,
    PRIMARY KEY (save_id, turn_id),
    FOREIGN KEY (save_id) REFERENCES Saves(save_id) ON DELETE CASCADE
);
"""


def ensure_legacy_bag_table(conn: sqlite3.Connection) -> None:
    conn.execute(_DDL_ITEMS_INVENTORY)


def ensure_item_instances_table(conn: sqlite3.Connection) -> None:
    """Created on an old database, the table takes over the flat bag. Only then: doing it
    whenever the table is empty would give back the items of a player who dropped them all."""
    is_new = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='Item_Instances';"
    ).fetchone() is None
    conn.execute(_DDL_ITEM_INSTANCES)
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_item_instances_holder ON Item_Instances(save_id, holder_kind, holder_id);"
    )
    ensure_legacy_bag_table(conn)
    if is_new:
        _migrate_flat_inventory_to_instances(conn)


def ensure_inventory_snapshots_table(conn: sqlite3.Connection) -> None:
    conn.execute(_DDL_INVENTORY_SNAPSHOTS)


def _migrate_flat_inventory_to_instances(conn: sqlite3.Connection) -> None:
    """Copy the Items_Inventory rows into Item_Instances.

    Missing Item_Definitions are created so a month-old bag (no catalog)
    still migrates instead of failing the FK and looking empty.
    """
    rows = conn.execute(
        "SELECT save_id, entity_id, item_id, quantity FROM Items_Inventory "
        "WHERE quantity > 0;"
    ).fetchall()
    for save_id, entity_id, item_id, quantity in rows:
        pretty = str(item_id).replace("_", " ").strip().title() or item_id
        conn.execute(
            "INSERT OR IGNORE INTO Item_Definitions "
            "(item_id, name, description, category, weight, rarity) VALUES (?, ?, '', 'misc', 0, 'common');",
            (item_id, pretty),
        )
        try:
            conn.execute(
                "INSERT INTO Item_Instances "
                "(instance_id, save_id, item_id, quantity, holder_kind, holder_id) "
                "VALUES (?, ?, ?, ?, 'entity', ?);",
                (str(uuid.uuid4()), save_id, item_id, int(quantity), entity_id),
            )
        except sqlite3.Error:
            logger.warning(
                "Skipped inventory row %s/%s/%s during migrate",
                save_id, entity_id, item_id, exc_info=True,
            )
