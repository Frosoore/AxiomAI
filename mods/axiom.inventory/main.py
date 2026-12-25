"""mods/axiom.inventory/main.py

Official mod: axiom.inventory (Emergent Nested Inventory & Item Trees)
Provides:
1. Nested item/container trees (entities, containers, locations up to depth 5).
2. Slot contribution to axiom.turn:prompt_sections (equipment & nested inventory overview).
3. Slot contribution to axiom.turn:output_fields ("inventory_changes").
4. Slot provision axiom.inventory:actions (extensibility for custom inventory actions).
5. Service "inventory" registration for UI and engine queries.
"""

from __future__ import annotations

from typing import Any
import re
import sqlite3

from mods.axiom.inventory.inventory import (
    MAX_NEST_DEPTH,
    _holder_exists,
    _slug_item_id,
    find_in_holder,
    add_item,
    ensure_item_definition,
    format_inventory_prompt,
    list_instances,
    load_inventory_tree,
    move_item,
    remove_item,
    snapshot_present_inventory,
)
from axiom.db_helpers import load_entity_meta, resolve_entity_id, resolve_location_id, unpaid_amounts
from axiom.kernel.context import ModContext
from axiom.kernel.registry import SlotRule
from axiom.logger import logger
from axiom.options import SLOT as OPTIONS, option_value
from axiom.schema import get_connection


class InventoryService:
    """Public service exposed by axiom.inventory to the engine and UIs."""

    @staticmethod
    def entity_items(db_path: str, save_id: str, entity_id: str) -> list[dict[str, Any]]:
        """Items carried by one entity (flat, on-person)."""
        from mods.axiom.inventory.inventory import entity_inventory
        return entity_inventory(db_path, save_id, entity_id)

    @staticmethod
    def load_tree(db_path: str, save_id: str) -> list[dict[str, Any]]:
        return load_inventory_tree(db_path, save_id)

    @staticmethod
    def format_prompt(tree: list[dict[str, Any]], names: dict[str, str] | None = None) -> str:
        return format_inventory_prompt(tree, names)

    @staticmethod
    def move(
        db_path: str,
        save_id: str,
        instance_id: str,
        dest_kind: str,
        dest_id: str,
        quantity: int = 1,
    ) -> None:
        with get_connection(db_path) as conn:
            move_item(conn, save_id, instance_id, dest_kind, dest_id, quantity=quantity)
            snapshot_present_inventory(conn, save_id)

    @staticmethod
    def add(
        db_path: str,
        save_id: str,
        item_id: str,
        quantity: int = 1,
        holder_kind: str = "entity",
        holder_id: str = "player",
        name: str = "",
        is_container: bool = False,
    ) -> str:
        with get_connection(db_path) as conn:
            inst = add_item(
                conn,
                save_id,
                item_id,
                quantity=quantity,
                holder_kind=holder_kind,
                holder_id=holder_id,
                name=name,
                is_container=is_container,
            )
            snapshot_present_inventory(conn, save_id)
            return inst

    # During a turn (hooks, handlers of the AI's fields): written with the turn, or not at all
    # when it fails. `add` and `move` are for the rest of the time (a button, an import).

    @staticmethod
    def add_in_turn(
        turn_ctx: Any, item_id: str, quantity: int = 1, holder_id: str = "", *,
        holder_kind: str = "entity", name: str = "", is_container: bool = False,
    ) -> None:
        holder = holder_id or turn_ctx.player_entity_id
        _stage(turn_ctx, "add", item_id, quantity, holder_kind, holder, lambda conn, save: add_item(
            conn, save, item_id, quantity=quantity, holder_kind=holder_kind, holder_id=holder, name=name,
            is_container=is_container))

    @staticmethod
    def remove_in_turn(
        turn_ctx: Any, item_id: str, quantity: int = 1, holder_id: str = "", *, holder_kind: str = "entity"
    ) -> None:
        holder = holder_id or turn_ctx.player_entity_id
        _stage(turn_ctx, "remove", item_id, quantity, holder_kind, holder, lambda conn, save: remove_item(
            conn, save, instance_id=find_in_holder(conn, save, _slug_item_id(item_id), holder_kind, holder), quantity=quantity))

    @staticmethod
    def move_in_turn(
        turn_ctx: Any, item_id: str, dest_id: str, quantity: int = 1, holder_id: str = "", *,
        holder_kind: str = "entity", dest_kind: str = "entity",
    ) -> None:
        holder = holder_id or turn_ctx.player_entity_id

        def write(conn: sqlite3.Connection, save: str) -> None:
            found = find_in_holder(conn, save, _slug_item_id(item_id), holder_kind, holder)
            move_item(conn, save, found or "", dest_kind, dest_id, quantity=quantity)

        _stage(turn_ctx, "move", item_id, quantity, holder_kind, holder, write,
               dest_holder_kind=dest_kind, dest_holder_id=dest_id)


def _stage(
    turn_ctx: Any, action: str, item_id: str, quantity: int, holder_kind: str, holder_id: str, write: Any, **more: Any
) -> None:
    """Do ``write`` with the turn and record it, as for what the narrator says."""
    batch = turn_ctx.write_batch
    change = {"action": action, "item_id": _slug_item_id(item_id), "quantity": quantity, "entity_id": holder_id,
              "holder_kind": holder_kind, "holder_id": holder_id, **more}

    def op(conn: sqlite3.Connection, save_id: str, turn_id: int) -> None:
        from mods.axiom.inventory.inventory import InventoryError
        try:
            write(conn, save_id)
        except InventoryError as err:
            logger.warning("[axiom.inventory] %s of %s asked by a mod refused: %s", action, item_id, err)
            return
        batch.events.append((save_id, turn_id, f"inventory_{action}", change["item_id"], change))

    batch.stage_op(op)


def _describe_change(conn: sqlite3.Connection, save_id: str, kind: str, change: dict[str, Any]) -> dict[str, Any]:
    """One recorded change of an object, for the player (slot axiom.turn:recorded_changes)."""
    def holder(holder_kind: Any, holder_id: Any) -> tuple[str, str]:
        for _ in range(MAX_NEST_DEPTH):  # the one who holds the bag
            if holder_kind != "instance":
                break
            row = conn.execute("SELECT holder_kind, holder_id FROM Item_Instances WHERE save_id = ? AND instance_id = ?;",
                               (save_id, holder_id)).fetchone()
            if row is None:
                return "", ""
            holder_kind, holder_id = row
        table, key = ("Locations", "location_id") if holder_kind == "location" else ("Entities", "entity_id")
        row = conn.execute(f"SELECT name FROM {table} WHERE {key} = ?;", (holder_id,)).fetchone()
        return str(row[0]) if row else str(holder_id or ""), str(holder_id or "")

    action = kind.removeprefix("inventory_")
    row = conn.execute("SELECT name FROM Item_Definitions WHERE item_id = ?;", (change.get("item_id"),)).fetchone()
    here, who = holder(change.get("holder_kind") or "entity", change.get("holder_id") or change.get("entity_id"))
    there = holder(change.get("dest_holder_kind"), change.get("dest_holder_id"))[0] if action == "move" else ""
    return {
        "kind": "item", "action": action, "item_id": change.get("item_id"),
        "item_name": str((row and row[0]) or change.get("name") or change.get("item_id")),
        "quantity": int(change.get("quantity", 1) or 1),
        "from_name": "" if action == "add" else here, "to_name": here if action == "add" else there,
        "holder_id": who,
    }


def _set_counted(conn: sqlite3.Connection, save_id: str, kind: str, change: dict[str, Any], counted: bool) -> None:
    """Do again, or undo, a recorded change of an object of the last turn."""
    from axiom.turn_changes import ChangeError
    from mods.axiom.inventory.inventory import InventoryError

    action, item, many = kind.removeprefix("inventory_"), str(change.get("item_id")), int(change.get("quantity", 1) or 1)
    here = (str(change.get("holder_kind") or "entity"), str(change.get("holder_id") or change.get("entity_id")))
    there = (str(change.get("dest_holder_kind") or ""), str(change.get("dest_holder_id") or ""))
    if action == "move":
        start, end = (here, there) if counted else (there, here)
    else:
        start, end = (None, here) if (action == "add") == counted else (here, None)
    try:
        found = find_in_holder(conn, save_id, item, *start) if start else None
        if start and found is None:
            raise InventoryError("Item not found in that holder.")
        if start and end:
            move_item(conn, save_id, found, *end, quantity=many)
        elif start:
            remove_item(conn, save_id, instance_id=found, quantity=many)
        else:
            add_item(conn, save_id, item, quantity=many, holder_kind=end[0], holder_id=end[1])
    except InventoryError as err:
        raise ChangeError("moved_on", str(err)) from err


def _resolve_inventory_holder(change: dict[str, Any], default_entity_id: str) -> tuple[str, str]:
    if change.get("holder_kind") and change.get("holder_id"):
        return str(change["holder_kind"]), str(change["holder_id"])
    if change.get("location_id"):
        return "location", str(change["location_id"])
    if change.get("entity_id"):
        return "entity", str(change["entity_id"])
    return "entity", default_entity_id


def _use_known_ids(db_path: str, change: dict[str, Any], player: str) -> None:
    """The names a narrator writes ("ysa", "the tavern") become the ids of the game, as for the stats."""
    meta = load_entity_meta(db_path)

    def entity(raw: Any) -> str:
        return player if str(raw).strip().lower() == "player" else resolve_entity_id(str(raw), {}, meta)

    for key, kind in (("entity_id", "entity"), ("location_id", "location"),
                      ("holder_id", change.get("holder_kind")), ("dest_holder_id", change.get("dest_holder_kind"))):
        if change.get(key) and kind == "entity":
            change[key] = entity(change[key])
        elif change.get(key) and kind == "location":
            change[key] = resolve_location_id(db_path, str(change[key]))


def _names_an_owned_object(
    conn: sqlite3.Connection, save_id: str, item_id: str, holder_kind: str, holder_id: str
) -> str | None:
    """item_id of the only object of the holder that this unknown name can mean: narrators
    write "hempen_rope" for the "rope_20_brasses" they gave ten turns before."""
    if conn.execute(
        "SELECT 1 FROM Item_Instances WHERE save_id = ? AND item_id = ? LIMIT 1;", (save_id, item_id)
    ).fetchone():
        return None

    def words(name: str) -> tuple[set[str], str]:
        parts = name.split("_")
        parts = [w for i, w in enumerate(parts) if not w.isdigit() and not (i and parts[i - 1].isdigit())]  # "20 brasses"
        small = next((i for i, w in enumerate(parts) if i and w in _LINK_WORDS), len(parts))
        return {w for w in parts if w not in _LINK_WORDS}, parts[small - 1] if parts else ""  # its main word

    def agree(one: set[str], other: set[str]) -> bool:
        """No detail against another: an iron key is not the brass key."""
        few, many = sorted((one, other), key=len)
        return all(any(a[:4] == b[:4] for b in many) for a in few)

    said, head = words(item_id)
    owned = {r[0] for r in conn.execute("SELECT DISTINCT item_id FROM Item_Instances WHERE save_id = ?;", (save_id,))
             if find_in_holder(conn, save_id, r[0], holder_kind, holder_id)}
    same = []
    for one in owned:
        its, main = words(one)
        if head in its:
            shared = head
        elif main in said:
            shared = main
        else:
            continue
        if agree(said - {shared}, its - {shared}):
            same.append(one)
    return same[0] if len(same) == 1 else None


_LINK_WORDS = frozenset("of de du des d del della di da do dos von van en in à a la le les the with avec con mit".split())

# "In the inventory", "in the pocket": on the character, not in an object.
_ON_PERSON = frozenset(
    "inventory inventaire inventario inventar inventário pocket pockets poche poches bolsillo bolsillos tasca tasche "
    "bolso bolsos hosentasche hand hands main mains mano manos mani mão mãos hände player joueur jugador".split()
)


def _find_nested(
    conn: sqlite3.Connection, save_id: str, item_id: str, holder_kind: str, holder_id: str
) -> Any:
    """(instance_id, quantity) of an item kept inside a container of the holder, or None."""
    found = find_in_holder(conn, save_id, item_id, holder_kind, holder_id)
    return found and conn.execute(
        "SELECT instance_id, quantity FROM Item_Instances WHERE save_id = ? AND instance_id = ?;",
        (save_id, found),
    ).fetchone()


def _is_kept_in(
    conn: sqlite3.Connection, save_id: str, item_id: str, container_id: str, holder_kind: str, holder_id: str
) -> bool:
    found = find_in_holder(conn, save_id, item_id, holder_kind, holder_id)
    return bool(found) and conn.execute(
        "SELECT 1 FROM Item_Instances i JOIN Item_Instances c ON i.holder_kind = 'instance' AND "
        "c.instance_id = i.holder_id WHERE i.instance_id = ? AND c.item_id = ?;", (found, container_id),
    ).fetchone() is not None


def _only_one(conn: sqlite3.Connection, item_id: str) -> bool:
    """True for an object that its author made unique: the game never holds two of it."""
    row = conn.execute("SELECT rarity FROM Item_Definitions WHERE item_id = ?;", (item_id,)).fetchone()
    return row is not None and str(row[0]).lower() == "unique"


#: The story says that it is one more.
_ANOTHER = re.compile(
    r"(?i)\b(?:another|second|one more|autre|deuxième|seconde|encore une?|otra|otro|segund[ao]|outr[ao]|andere[nrs]?|weitere[nrs]?|"
    r"noch eine?n?|zweite[nrs]?|altr[ao]|un['’]altr[ao]|second[ao]|друг(?:ой|ая|ое|ую)|втор(?:ой|ая|ое|ую)|ещё од[а-я]+)\b|"
    r"もう一|別の|二つ目|另一|又一|第二|또 하나|다른|두 번째")


def _the_same_object(
    conn: sqlite3.Connection, save_id: str, change: dict[str, Any], actor: str, paid: bool = False, put_away: int = 0
) -> tuple[str, str, str] | None:
    """(instance, holder kind, holder) of the object that an "add" brings back, None if it is
    a new one. Narrators often write "add" for something found again or handed over, which
    would leave one where it was. ``paid``: someone who pays gets a new one. ``put_away``: the turn
    before, when an object received then may only be put in a pocket now."""
    item_id, quantity = change["item_id"], int(change.get("quantity", 1))
    rows = {r["instance_id"]: r for r in conn.execute(
        "SELECT instance_id, item_id, quantity, holder_kind, holder_id FROM Item_Instances WHERE save_id = ?;", (save_id,)
    )}

    def owner(kind: str, holder: str) -> tuple[str, str]:
        for _ in rows:
            if kind != "instance" or holder not in rows:
                break
            kind, holder = rows[holder]["holder_kind"], rows[holder]["holder_id"]
        return kind, holder

    copies = [r for r in rows.values() if r["item_id"] == item_id]
    if copies and _only_one(conn, item_id):
        return (copies[0]["instance_id"], copies[0]["holder_kind"], copies[0]["holder_id"])
    to = owner(str(change["holder_kind"]), str(change["holder_id"]))
    if put_away and quantity == 1 and not paid and len(copies) == 1 and int(copies[0]["quantity"] or 0) == 1 \
            and owner(copies[0]["holder_kind"], copies[0]["holder_id"]) == to and conn.execute(
                "SELECT 1 FROM Event_Log WHERE save_id = ? AND turn_id = ? AND target_entity = ? AND event_type = 'inventory_add' "
                "AND json_extract(payload, '$.undone') IS NULL LIMIT 1;", (save_id, put_away, item_id)).fetchone():
        # "The key is yours", then "you put it in your pocket": told in two turns, one key.
        return (copies[0]["instance_id"], str(change["holder_kind"]), str(change["holder_id"]))
    found = [
        (r["instance_id"], *at) for r in copies
        if int(r["quantity"] or 0) >= quantity and (at := owner(r["holder_kind"], r["holder_id"])) != to
    ]
    for source in found:
        if source[1:] == ("entity", actor):  # the player puts it down or gives it
            return source
    if to[0] != "entity":
        return None
    places = dict(conn.execute(
        "SELECT entity_id, stat_value FROM State_Cache WHERE save_id = ? AND stat_key = 'Location';", (save_id,)
    ).fetchall())
    here = places.get(to[1])
    for source in found:
        if here and source[1:] == ("location", here) and not paid:
            return source
    if len(copies) != 1 or not found or int(copies[0]["quantity"] or 0) != quantity:
        return None
    if here and found[0][1] == "entity" and places.get(found[0][2]) == here:
        return found[0]
    had_it = conn.execute(
        "SELECT 1 FROM Event_Log WHERE save_id = ? AND target_entity = ? AND event_type LIKE 'inventory_%' "
        "AND json_extract(payload, '$.entity_id') = ? LIMIT 1;", (save_id, item_id, to[1]),
    ).fetchone()
    return found[0] if had_it and not paid else None


def _take_instead_of_add(db_path: str, save_id: str, change: dict[str, Any], actor: str, paid: bool, put_away: int = 0) -> None:
    """Turn an "add" into a "move" when the object is already in the game."""
    from mods.axiom.inventory.inventory import MAX_NEST_DEPTH, _depth_of, _subtree_height, _would_cycle

    with get_connection(db_path) as conn:
        if _only_one(conn, change["item_id"]):
            change["quantity"], change["_unique"] = 1, True
        source = _the_same_object(conn, save_id, change, actor, paid, put_away)
        if source is None:
            return
        to = (str(change["holder_kind"]), str(change["holder_id"]))
        if source[1:] == to:  # a unique object that is already there
            change["quantity"] = 0
            return
        depth = _depth_of(conn, *to, save_id=save_id) + (2 if "_pending_container" in change else 1)
        if _would_cycle(conn, source[0], *to, save_id=save_id) or (
            depth + _subtree_height(conn, source[0], save_id=save_id) > MAX_NEST_DEPTH
        ):
            return
    change.update(
        action="move", instance_id=source[0], holder_kind=source[1], holder_id=source[2], entity_id=source[2],
        dest_holder_kind=to[0], dest_holder_id=to[1],
    )


def validate_inventory_change(
    db_path: str,
    save_id: str,
    change: dict[str, Any],
    default_entity_id: str = "player",
    placed: set[tuple[str, str]] | None = None,
    received: set[str] | None = None,
) -> tuple[bool, str]:
    """Validates an inventory mutation and normalizes holders/containers. ``placed``: the
    (item, place) that earlier changes of the same turn leave somewhere. ``received``: the
    items that the same turn adds, which are no other name of what is already owned."""
    item_id = change.get("item_id")
    action = change.get("action")
    if not item_id or action not in ("add", "remove", "move"):
        return False, "Malformed inventory change (missing item_id or invalid action)."

    change["item_id"] = _slug_item_id(str(item_id))
    item_id = change["item_id"]
    for key in ("container_id", "container_name", "container"):
        if str(change.get(key) or "").strip().lower() in _ON_PERSON:
            change[key] = ""
    try:
        quantity = int(change.get("quantity", 1))
    except (ValueError, TypeError):
        return False, "Inventory quantity must be a whole number."
    if quantity <= 0:
        return False, "Inventory quantity must be a positive whole number."

    _use_known_ids(db_path, change, default_entity_id)
    holder_kind, holder_id = _resolve_inventory_holder(change, default_entity_id)
    owner = str(change.get("entity_id") or "")
    if action == "remove" and change.get("dest_holder_id"):
        with get_connection(db_path) as conn:
            had = change["dest_holder_id"] == owner and find_in_holder(conn, save_id, item_id, "entity", owner)
        if not had:  # taken from somewhere to be put elsewhere
            action = change["action"] = "move"
    if holder_kind == "location" and owner and not (change.get("holder_kind") and change.get("holder_id")):
        # Narrators often give both, the place being where the scene happens: the object is
        # carried, unless only that place has it (or the container named).
        wanted = _slug_item_id(str(
            change.get("container_id") or change.get("container_name") or change.get("container") or ""
        )) if action == "add" else item_id
        with get_connection(db_path) as conn:
            in_place = wanted and (
                (wanted, holder_id) in (placed or ()) or find_in_holder(conn, save_id, wanted, "location", holder_id)
            )
            on_owner = wanted and find_in_holder(conn, save_id, wanted, "entity", owner)
            if (on_owner or not in_place) and _holder_exists(conn, "entity", owner, save_id=save_id):
                holder_kind, holder_id = "entity", owner
    if action in ("move", "remove") and not change.get("instance_id") and item_id not in (received or ()):
        with get_connection(db_path) as conn:
            known = _names_an_owned_object(conn, save_id, item_id, holder_kind, holder_id)
        if known:
            item_id = change["item_id"] = known
    change["holder_kind"] = holder_kind
    change["holder_id"] = holder_id
    change["entity_id"] = holder_id if holder_kind == "entity" else change.get("entity_id") or holder_id

    container_target = str(
        change.get("container_id")
        or change.get("container_name")
        or change.get("container")
        or ""
    ).strip()

    if container_target and action != "remove" and change.get("is_container"):
        change["is_container"] = False  # said of the bag: a rope that is a container piles up beside the others

    # Read-only validation (0d, R2-I-7): a new Item_Definitions row for an
    # emergent item is created by add_item when the turn's write batch commits,
    # so an aborted turn leaves no definition behind.
    with get_connection(db_path) as conn:
        if action == "move":
            # Where it goes, as far as the narrator says it ("location" alone: the place it gives).
            to_kind = str(change.get("dest_holder_kind") or ("entity" if change.get("dest_holder_id") else ""))
            to_id = str(change.get("dest_holder_id") or "")
            if not to_id and to_kind in ("entity", "location"):
                to_id = str(change.get(f"{to_kind}_id") or "")
            if not to_id and not container_target and owner and change.get("location_id"):  # between the two
                to_kind = "location" if holder_kind == "entity" else "entity"
                to_id = str(change["location_id"]) if to_kind == "location" else owner
            to_known = bool(to_id) and _holder_exists(conn, to_kind, to_id, save_id=save_id)
            if container_target and to_known and (to_kind, to_id) != (holder_kind, holder_id) and _is_kept_in(
                conn, save_id, item_id, _slug_item_id(container_target), holder_kind, holder_id
            ):
                container_target = ""  # the hiding place it is taken from, not one of the new holder
            if container_target:
                cid = _slug_item_id(container_target)
                near = (to_kind, to_id) if to_known else (holder_kind, holder_id)
                # The container that is there first, then any other.
                found = find_in_holder(conn, save_id, cid, *near)
                row = (found,) if found else conn.execute(
                    "SELECT instance_id FROM Item_Instances "
                    "WHERE save_id = ? AND (instance_id = ? OR item_id = ?);",
                    (save_id, container_target, cid),
                ).fetchone() if not to_known else None
                if row:
                    change["dest_holder_kind"] = "instance"
                    change["dest_holder_id"] = row[0]
                elif near[0] != "instance":  # made on the way, as for an "add" ("belt", "floorboard")
                    change["dest_holder_kind"], change["dest_holder_id"] = near
                    change["_pending_container"] = {
                        "item_id": cid, "name": container_target, "holder_kind": near[0], "holder_id": near[1],
                    }
                else:
                    return False, f"Target container not found: {container_target}"
            elif to_id:
                if not to_known:
                    return False, f"Unknown destination holder: {to_kind}:{to_id}"
                change["dest_holder_kind"] = to_kind
                change["dest_holder_id"] = to_id
            else:
                return False, "Move action missing destination container or holder."

            if change.get("instance_id") and not conn.execute(
                "SELECT 1 FROM Item_Instances WHERE save_id = ? AND instance_id = ? AND item_id = ?;",
                (save_id, str(change["instance_id"]), item_id),
            ).fetchone():
                change.pop("instance_id")  # that of another object
            if not change.get("instance_id"):
                inst_row = conn.execute(
                    "SELECT instance_id, quantity FROM Item_Instances "
                    "WHERE save_id = ? AND item_id = ? AND holder_kind = ? AND holder_id = ? "
                    "LIMIT 1;",
                    (save_id, item_id, holder_kind, holder_id),
                ).fetchone() or _find_nested(conn, save_id, item_id, holder_kind, holder_id)
                taker = (change["dest_holder_kind"], change["dest_holder_id"])
                if not inst_row:  # the narrator names the one who takes it, not the place it was in
                    source = _the_same_object(
                        conn, save_id, {**change, "holder_kind": taker[0], "holder_id": taker[1]}, default_entity_id
                    )
                    if source:
                        inst_row = (source[0], quantity)
                        change["holder_kind"], change["holder_id"] = source[1:]
                    elif taker == (holder_kind, holder_id) and holder_kind == "entity" and "_pending_container" not in change:
                        change["action"] = "add"  # not known to the game yet: received now
                        return True, ""
                if inst_row:
                    if int(inst_row[1] or 0) < quantity:
                        return False, f"Insufficient quantity to move {item_id} (has {inst_row[1]}, needs {quantity})."
                    change["instance_id"] = inst_row[0]
                else:
                    return False, f"Item instance not found to move: {item_id}"
            else:
                inst_row = conn.execute(
                    "SELECT quantity FROM Item_Instances WHERE save_id = ? AND instance_id = ?;",
                    (save_id, str(change["instance_id"])),
                ).fetchone()
                if not inst_row:
                    return False, f"Item instance not found to move: {change['instance_id']}"
                if int(inst_row[0] or 0) < quantity:
                    return False, f"Insufficient quantity to move {item_id} (has {inst_row[0]}, needs {quantity})."

            from mods.axiom.inventory.inventory import (
                MAX_NEST_DEPTH,
                InventoryError,
                _depth_of,
                _subtree_height,
                _would_cycle,
            )
            dest_k = str(change["dest_holder_kind"])
            dest_i = str(change["dest_holder_id"])
            inst_i = str(change["instance_id"])
            if _would_cycle(conn, inst_i, dest_k, dest_i, save_id=save_id):
                return False, "Cannot move a container into itself."
            try:
                dest_depth = _depth_of(conn, dest_k, dest_i, save_id=save_id)
                extra = _subtree_height(conn, inst_i, save_id=save_id)
            except InventoryError as exc:
                return False, str(exc)
            if dest_depth + 1 + ("_pending_container" in change) + extra > MAX_NEST_DEPTH:
                return False, f"Inventory nest exceeds {MAX_NEST_DEPTH} levels."

        elif action == "add":
            if not _holder_exists(conn, holder_kind, holder_id, save_id=save_id):
                return False, f"Unknown holder: {holder_kind}:{holder_id}"
            from mods.axiom.inventory.inventory import MAX_NEST_DEPTH, InventoryError, _depth_of
            try:
                base_depth = _depth_of(conn, holder_kind, holder_id, save_id=save_id)
            except InventoryError as exc:
                return False, str(exc)
            if base_depth + 1 > MAX_NEST_DEPTH:
                return False, f"Inventory nest exceeds {MAX_NEST_DEPTH} levels."
            if container_target and holder_kind != "instance":
                cid = _slug_item_id(container_target)
                existing = find_in_holder(conn, save_id, cid, holder_kind, holder_id)
                if existing:
                    if _depth_of(conn, "instance", existing, save_id=save_id) + 1 > MAX_NEST_DEPTH:
                        return False, f"Inventory nest exceeds {MAX_NEST_DEPTH} levels."
                    change["holder_kind"] = "instance"
                    change["holder_id"] = existing
                else:
                    change["_pending_container"] = {
                        "item_id": cid,
                        "name": container_target,
                        "holder_kind": holder_kind,
                        "holder_id": holder_id,
                    }

        elif action == "remove":
            if container_target and holder_kind != "instance":
                cid = _slug_item_id(container_target)
                container = find_in_holder(conn, save_id, cid, holder_kind, holder_id)
                if container:
                    holder_kind = "instance"
                    holder_id = container
                    change["holder_kind"] = holder_kind
                    change["holder_id"] = holder_id
                else:
                    return False, f"Unknown container: {container_target}"
            row = conn.execute(
                "SELECT instance_id, quantity FROM Item_Instances "
                "WHERE save_id = ? AND item_id = ? AND holder_kind = ? AND holder_id = ? "
                "ORDER BY quantity DESC LIMIT 1;",
                (save_id, item_id, holder_kind, holder_id),
            ).fetchone()
            if row is None and not container_target:  # in one of the bags of the holder
                row = _find_nested(conn, save_id, item_id, holder_kind, holder_id)
                if row:
                    change["holder_kind"], change["holder_id"] = conn.execute(
                        "SELECT holder_kind, holder_id FROM Item_Instances WHERE save_id = ? AND instance_id = ?;",
                        (save_id, row[0]),
                    ).fetchone()
            current_qty = int(row[1] or 0) if row else 0
            if current_qty < quantity:
                return False, f"Insufficient quantity for {item_id} (has {current_qty}, needs {quantity})."
            if row and current_qty == quantity:
                child = conn.execute(
                    "SELECT 1 FROM Item_Instances WHERE save_id = ? AND holder_kind = 'instance' AND holder_id = ? LIMIT 1;",
                    (save_id, row[0]),
                ).fetchone()
                if child:
                    return False, f"Cannot remove non-empty container {item_id}."

    return True, ""


def _how_many(db_path: str, save_id: str, change: dict[str, Any]) -> int:
    with get_connection(db_path) as conn:
        row = conn.execute("SELECT quantity FROM Item_Instances WHERE save_id = ? AND instance_id = ?;",
                           (save_id, str(change.get("instance_id")))).fetchone()
    return int(row[0] or 0) if row else 0


def _pass_on(change: dict[str, Any], accepted: list[tuple[dict[str, Any], dict[str, Any]]]) -> bool:
    """An object that this very turn gave to the holder goes on to somebody else, or is gone:
    corrects the "add" already accepted. False when there is none."""
    for pair in accepted:
        added, public = pair
        if added["action"] != "add" or added["item_id"] != change["item_id"] or added["holder_id"] != change.get("holder_id"):
            continue
        if int(added.get("quantity", 1)) != int(change.get("quantity", 1)) or "_pending_container" in change:
            return False
        if change["action"] == "remove":
            added["quantity"] = 0
            return True
        if not change.get("dest_holder_id"):
            return False
        to = {"holder_kind": change["dest_holder_kind"], "holder_id": change["dest_holder_id"]}
        for entry in (added, public):
            entry.update(to, entity_id=change["dest_holder_id"])
        return True
    return False


def _bought_without_money(raw_changes: list[Any], ctx: Any) -> set[str]:
    """The objects that somebody gets in a turn where they cannot pay: the narrator let them
    buy what they cannot afford, and the object stays where it was."""
    db_path, player = getattr(ctx, "db_path", ""), getattr(ctx, "player_entity_id", "player")
    unpaid, paid = unpaid_amounts(db_path, getattr(ctx, "raw_state_changes", None) or [], getattr(ctx, "all_stats", None) or {})
    broke = set(unpaid) - paid  # who also paid something else may well own it
    if not broke:
        return set()
    meta = load_entity_meta(db_path)

    def who(raw: Any) -> str:
        return resolve_entity_id(str(raw or player), ctx.all_stats, meta)

    got = set()
    for change in raw_changes:
        if not isinstance(change, dict):
            continue
        if change.get("action") == "add" and not (change.get("location_id") and not change.get("entity_id")):
            buyer = who(change.get("entity_id"))
        elif change.get("action") == "move" and change.get("dest_holder_id") and who(change.get("entity_id")) != who(change["dest_holder_id"]):
            buyer = who(change["dest_holder_id"])
        else:
            continue
        if buyer in broke:
            got.add(_slug_item_id(str(change.get("item_id") or "")))
    return got


def handle_inventory_changes(raw_changes: Any, ctx: Any) -> None:
    """Slot handler for axiom.turn:output_fields 'inventory_changes'."""
    if not isinstance(raw_changes, list):
        return
    db_path = getattr(ctx, "db_path", "")
    save_id = getattr(ctx, "save_id", "")
    default_player = getattr(ctx, "player_entity_id", "player")

    rejections: list[str] = []
    unaffordable = _bought_without_money(raw_changes, ctx)
    if unaffordable:
        reason = f"it could not be paid for, so {', '.join(sorted(unaffordable))} stays where it was"
        refused = [c for c in raw_changes if isinstance(c, dict) and _slug_item_id(str(c.get("item_id") or "")) in unaffordable]
        raw_changes = [c for c in raw_changes if c not in refused]
        detailed = getattr(ctx, "rejected_changes_detailed", None)
        if detailed is not None:
            detailed.extend({**c, "reason": reason} for c in refused)
        if callable(getattr(ctx, "queue_correction", None)):
            ctx.queue_correction(reason)
    # (change to apply, its public form): each change is validated against the
    # state before the turn; the event is written only once it is really applied.
    valid_changes: list[tuple[dict[str, Any], dict[str, Any]]] = []
    placed: set[tuple[str, str]] = set()
    arrived: set[tuple[str, str]] = set()
    left: dict[tuple[str, str], dict[str, int]] = {}  # (item, from) -> how many went to whom
    received = {
        _slug_item_id(str(c.get("item_id") or "")) for c in raw_changes if isinstance(c, dict) and c.get("action") == "add"
    }
    # An object that the same answer also takes away or moves needs no guess; nor one already guessed.
    settled = {
        _slug_item_id(str(c.get("item_id") or "")) for c in raw_changes
        if isinstance(c, dict) and c.get("action") in ("remove", "move")
    }
    buyers = {
        str(c.get("entity_id")) for c in getattr(ctx, "raw_state_changes", None) or []
        if isinstance(c, dict) and str(c.get("delta") or "").strip().startswith("-")
    }
    for raw_change in raw_changes:
        if not isinstance(raw_change, dict):
            continue
        change = {k: v for k, v in raw_change.items() if not str(k).startswith("_")}  # "_": ours only
        valid, reason = validate_inventory_change(db_path, save_id, change, default_player, placed, received)
        if not valid and change.get("item_id") in received and _pass_on(change, valid_changes):
            continue  # received and given away in the same turn
        if valid:
            # "Moved from A to B" with "removed from A" or "added to B": said twice, one object.
            gone = left.setdefault((change["item_id"], str(change["holder_id"])), {})
            if change["action"] == "remove" and gone and int(change.get("quantity", 1)) in (*gone.values(), sum(gone.values())):
                continue
            if change["action"] == "move":
                to, many = str(change["dest_holder_id"]), int(change.get("quantity", 1))
                if gone and (gone.get(to) == many or sum(gone.values()) + many > _how_many(db_path, save_id, change)):
                    continue
                gone[to] = gone.get(to, 0) + many
                arrived.add((change["item_id"], str(change["dest_holder_id"])))
            elif change["action"] == "add" and (change["item_id"], str(change["holder_id"])) in arrived:
                continue
            if change["action"] == "add" and change["holder_kind"] == "location":
                placed.add((change["item_id"], str(change["holder_id"])))
            if change["action"] == "add" and change["item_id"] not in settled:
                again = [c["item_id"] for c, _public in valid_changes].count(change["item_id"]) or _ANOTHER.search(
                    str(getattr(ctx, "narrative_text", "") or ""))
                _take_instead_of_add(db_path, save_id, change, default_player, str(change["entity_id"]) in buyers,
                                     0 if again else int(getattr(ctx, "turn_id", 0) or 0) - 1)
                if change["action"] == "move":
                    settled.add(change["item_id"])
            clean_change = {k: v for k, v in change.items() if not str(k).startswith("_")}
            ctx.inventory_changes.append(clean_change)
            valid_changes.append((dict(change), clean_change))
        else:
            msg = f"Inventory change rejected: {reason}"
            if not (change.get("action") == "remove" and "has 0," in reason):  # a prop never recorded
                rejections.append(msg)
            logger.debug("[axiom.inventory] Change rejected: %s (%s)", change, reason)

    for added, public in [pair for pair in valid_changes if pair[0].get("quantity") == 0]:
        valid_changes.remove((added, public))
        ctx.inventory_changes.remove(public)
        if added.get("action") == "add" and not added.get("_unique") and hasattr(getattr(ctx, "write_batch", None), "stage_event"):
            # Shown to the player as not counted: one click counts it, if it was a second one.
            ctx.write_batch.stage_event("inventory_add", {**public, "quantity": 1, "undone": True}, target_entity=added["item_id"])

    batch = getattr(ctx, "write_batch", None)
    if valid_changes and batch is not None and hasattr(batch, "stage_op"):
        def _apply_inventory_op(conn: sqlite3.Connection, sid: str, tid: int) -> None:
            from mods.axiom.inventory.inventory import (
                InventoryError,
                add_item,
                inventory_at,
                move_item,
                remove_item,
                snapshot_inventory,
            )
            if tid >= 1:
                if inventory_at(conn, sid, tid - 1) is None:
                    snapshot_inventory(conn, sid, tid - 1)
            failures: list[str] = []
            for ch, clean_change in valid_changes:
                action = ch.get("action")
                item_id = ch.get("item_id")
                quantity = int(ch.get("quantity", 1))
                holder_kind = ch.get("holder_kind") or "entity"
                holder_id = ch.get("holder_id") or ch.get("entity_id") or ""
                try:
                    pending = ch.pop("_pending_container", None)
                    if pending:
                        # Maybe added by an earlier change of this turn.
                        inst = find_in_holder(
                            conn, sid, pending["item_id"], pending["holder_kind"], pending["holder_id"]
                        )
                        if inst is None:
                            inst = add_item(
                                conn,
                                sid,
                                pending["item_id"],
                                quantity=1,
                                holder_kind=pending["holder_kind"],
                                holder_id=pending["holder_id"],
                                name=pending["name"],
                                is_container=True,
                            )
                        if action == "move":
                            ch["dest_holder_kind"], ch["dest_holder_id"] = "instance", inst
                        else:
                            holder_kind, holder_id = "instance", inst
                            ch["holder_kind"] = holder_kind
                            ch["holder_id"] = holder_id
                    if action == "add":
                        add_item(
                            conn,
                            sid,
                            item_id,
                            quantity=quantity,
                            holder_kind=holder_kind,
                            holder_id=holder_id,
                            name=str(ch.get("name") or ""),
                            is_container=bool(ch.get("is_container")),
                        )
                    elif action == "remove":
                        remove_item(
                            conn,
                            sid,
                            item_id=item_id,
                            holder_kind=holder_kind,
                            holder_id=holder_id,
                            quantity=quantity,
                        )
                    elif action == "move":
                        dest_kind = str(ch.get("dest_holder_kind") or holder_kind)
                        dest_id = str(ch.get("dest_holder_id") or holder_id)
                        instance_id = ch.get("instance_id")
                        if instance_id:
                            move_item(
                                conn,
                                sid,
                                instance_id,
                                dest_kind,
                                dest_id,
                                quantity=quantity,
                            )
                except InventoryError as exc:
                    # Validated against the state before the turn, refused now (e.g. the
                    # same item removed twice): no event, the change leaves the result
                    # and the narrator is told on the next turn.
                    logger.warning("[axiom.inventory] Inventory apply failed: %s", exc)
                    failures.append(f"Inventory change failed ({action} {item_id}): {exc}")
                    try:
                        ctx.inventory_changes.remove(clean_change)
                    except ValueError:
                        pass
                    continue
                # Same transaction: the batch writes its events after the staged ops.
                batch.events.append((sid, tid, f"inventory_{action}", item_id or "system", clean_change))
            if failures:
                hint = (
                    "[NARRATOR HINT: The previous action failed because "
                    + "; ".join(failures)
                    + ". Describe this failure naturally in the story. Do not mention this hint.]"
                )
                batch.events.append((sid, tid, "correction_hint", "system", {"hint": hint}))

        batch.stage_op(_apply_inventory_op)

    if rejections:
        lacking = all("Insufficient" in r for r in rejections)
        queue = getattr(ctx, "queue_correction" if lacking else "queue_data_error", None) or getattr(
            ctx, "queue_correction", None)
        if callable(queue):
            queue("; ".join(rejections))


_MAX_WORLD_OBJECTS = 30


def _objects_of_the_world(db_path: str) -> str:
    """The objects written by the universe or by a mod (those born in play have no description).
    Not those of the category "secret": the lore brings them in, or narrators hand them over at once."""
    with get_connection(db_path) as conn:
        rows = conn.execute(
            "SELECT item_id, name, description FROM Item_Definitions WHERE description != '' AND lower(category) != 'secret' "
            "ORDER BY item_id LIMIT ?;", (_MAX_WORLD_OBJECTS,)
        ).fetchall()
    return "\n".join(f"- {r[1]} ({r[0]}): {' '.join(str(r[2]).split())[:200]}" for r in rows)


def build_inventory_prompt_section(ctx: Any) -> dict[str, str] | None:
    """Dynamic prompt section builder providing the player's nested equipment/items."""
    db_path = getattr(ctx, "db_path", "")
    save_id = getattr(ctx, "save_id", "")
    if not db_path or not save_id:
        return None
    try:
        # A turn being rewritten starts from the inventory it found, not the one it left.
        at_turn = ctx.state_turn_id if getattr(ctx, "is_regeneration", False) else None
        tree = load_inventory_tree(db_path, save_id, at_turn)
        id_to_name = getattr(ctx, "id_to_name", None)
        text = format_inventory_prompt(tree, id_to_name)
        parts, records = [], []
        if text and text.strip() != "(empty)":
            parts.append(f"INVENTORY (nested: on person / in containers / at locations):\n{text}")
        objects = _objects_of_the_world(db_path) if option_value("axiom.inventory:world_objects", True) else ""
        if objects:
            records = [*parts, "OTHER OBJECTS OF THIS WORLD:\n" + "\n".join(line.split("): ", 1)[0] + ")" for line in objects.split("\n"))]
            parts.append("OBJECTS OF THIS WORLD (they exist somewhere, each under its item_id. An everyday one appears when the "
                         "story calls for it; a key, a clue, a letter, a secret thing is found LATE, by a player who looks "
                         f"in the right place for a reason, never by chance at the start):\n{objects}")
        if parts:
            return {"position": "system", "text": "\n\n".join(parts), "depth": 4, "check": "\n\n".join(records) or True}
    except Exception as err:
        logger.debug("[axiom.inventory] Error building prompt section: %s", err)
    return None


def carried_note(ctx: Any) -> dict[str, Any] | None:
    """What the player carries, next to their action: said only far above, narrators make them
    pull out what they do not have, and forget the rest."""
    if not getattr(ctx, "db_path", "") or not getattr(ctx, "save_id", ""):
        return None
    tree = load_inventory_tree(ctx.db_path, ctx.save_id, ctx.state_turn_id if ctx.is_regeneration else None)

    def names(nodes: list[dict[str, Any]]) -> list[str]:
        out = []
        for node in nodes:
            many = f" x{node['quantity']}" if node.get("quantity", 1) != 1 else ""
            inside = names(node.get("contents") or [])
            out.append(f"{node.get('name') or node.get('item_id')}{many}" + (f" ({', '.join(inside)})" if inside else ""))
        return out

    mine = [n for root in tree if root.get("holder_id") == ctx.player_entity_id for n in names(root.get("contents") or [])]
    who = ctx.id_to_name.get(ctx.player_entity_id, "The player")
    return {"position": "user", "text": (
        f"(CHECK FIRST: {who} carries {', '.join(mine[:40] + ['their clothes'])}. Nothing else. An object of the action that "
        "is neither in this list nor already in the scene does not exist: they search their pockets in vain, and the "
        "action cannot be done with it.)"
    )}


def init(ctx: ModContext) -> None:
    """Mod entry point."""
    # Expose service
    ctx.register_service("inventory", InventoryService())

    # Declare slots
    ctx.declare_slot("axiom.inventory:actions", SlotRule.COLLECT)

    # Contribute to axiom.turn slots (M5 structured output)
    ctx.contribute_slot(
        "axiom.turn:output_fields",
        {
            "name": "inventory_changes",
            "schema": [
                {
                    "entity_id": "...",
                    "item_id": "...",
                    "action": "add",
                    "quantity": 1,
                    "container_name": "",
                    "location_id": "",
                    "is_container": False,
                    "dest_holder_kind": "",
                    "dest_holder_id": "",
                }
            ],
            "instruction": (
                "When a character picks up, buys, is given, stores, or loses a physical object, "
                "emit inventory_changes. Use action \"add\", \"remove\", or \"move\", a snake_case item_id, "
                "and quantity. New items are allowed — invent a short item_id from the object name. "
                "Carried items: entity_id, with location_id left empty. Items left in a place: location_id, "
                "with entity_id left empty. Either may be in a container (container_name like \"purse\" or "
                "\"nightstand_drawer\"). "
                "One entry per object: an object found and put in a bag at once is a single \"add\" with "
                "container_name, never two. "
                "To move an item, give container_name (put it in that container) or dest_holder_kind "
                "(\"entity\" or \"location\") with dest_holder_id: take it out of a bag, drop it, give it. "
                "An object left in a place or held by someone, then taken, is a \"move\" to the one who takes it, "
                "never an \"add\": there would be two. "
                "Mark bags, purses, drawers, boxes with is_container true."
            ),
            "handler": handle_inventory_changes,
            "check": True,
        },
    )
    ctx.contribute_slot("axiom.turn:prompt_sections", build_inventory_prompt_section)
    ctx.contribute_slot("axiom.turn:prompt_sections", carried_note)

    ctx.contribute_slot("axiom.turn:recorded_changes", {
        "events": ["inventory_add", "inventory_remove", "inventory_move"], "part": "inventory",
        "describe": _describe_change, "set_counted": _set_counted,
    })

    ctx.contribute_slot(OPTIONS, {
        "name": "world_objects", "title": "List of the objects of the world", "saves": ["prompt"], "normal": True, "light": False,
        "loses": "The AI invents objects more often, instead of using those of the universe.",
    })

    # Contribute sidebar widget to axiom.ui.qt
    try:
        from mods.axiom.inventory.ui.inventory_view import InventoryTreeView
        ctx.contribute_slot("axiom.ui.qt:sidebar_widget", InventoryTreeView)
    except Exception as exc:
        logger.debug("[axiom.inventory] Could not load InventoryTreeView: %s", exc)

