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
import sqlite3

from mods.axiom.inventory.inventory import (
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
from axiom.kernel.context import ModContext
from axiom.kernel.registry import SlotRule
from axiom.logger import logger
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


def _resolve_inventory_holder(change: dict[str, Any], default_entity_id: str) -> tuple[str, str]:
    if change.get("holder_kind") and change.get("holder_id"):
        return str(change["holder_kind"]), str(change["holder_id"])
    if change.get("location_id"):
        return "location", str(change["location_id"])
    if change.get("entity_id"):
        return "entity", str(change["entity_id"])
    return "entity", default_entity_id


def _find_nested(
    conn: sqlite3.Connection, save_id: str, item_id: str, holder_kind: str, holder_id: str
) -> Any:
    """(instance_id, quantity) of an item kept inside a container of the holder, or None."""
    found = find_in_holder(conn, save_id, item_id, holder_kind, holder_id)
    return found and conn.execute(
        "SELECT instance_id, quantity FROM Item_Instances WHERE save_id = ? AND instance_id = ?;",
        (save_id, found),
    ).fetchone()


def validate_inventory_change(
    db_path: str,
    save_id: str,
    change: dict[str, Any],
    default_entity_id: str = "player",
    placed: set[tuple[str, str]] | None = None,
) -> tuple[bool, str]:
    """Validates an inventory mutation and normalizes holders/containers. ``placed``: the
    (item, place) that earlier changes of the same turn leave somewhere."""
    item_id = change.get("item_id")
    action = change.get("action")
    if not item_id or action not in ("add", "remove", "move"):
        return False, "Malformed inventory change (missing item_id or invalid action)."

    change["item_id"] = _slug_item_id(str(item_id))
    item_id = change["item_id"]
    try:
        quantity = int(change.get("quantity", 1))
    except (ValueError, TypeError):
        return False, "Inventory quantity must be a whole number."
    if quantity <= 0:
        return False, "Inventory quantity must be a positive whole number."

    holder_kind, holder_id = _resolve_inventory_holder(change, default_entity_id)
    owner = str(change.get("entity_id") or "")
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
    change["holder_kind"] = holder_kind
    change["holder_id"] = holder_id
    change["entity_id"] = holder_id if holder_kind == "entity" else change.get("entity_id") or holder_id

    container_target = str(
        change.get("container_id")
        or change.get("container_name")
        or change.get("container")
        or ""
    ).strip()

    # Read-only validation (0d, R2-I-7): a new Item_Definitions row for an
    # emergent item is created by add_item when the turn's write batch commits,
    # so an aborted turn leaves no definition behind.
    with get_connection(db_path) as conn:
        if action == "move":
            if container_target:
                cid = _slug_item_id(container_target)
                # The container of the same character first, then any other.
                found = find_in_holder(conn, save_id, cid, holder_kind, holder_id)
                row = (found,) if found else conn.execute(
                    "SELECT instance_id FROM Item_Instances "
                    "WHERE save_id = ? AND (instance_id = ? OR item_id = ?);",
                    (save_id, container_target, cid),
                ).fetchone()
                if row:
                    change["dest_holder_kind"] = "instance"
                    change["dest_holder_id"] = row[0]
                else:
                    return False, f"Target container not found: {container_target}"
            elif change.get("dest_holder_id"):
                dest_kind = str(change.get("dest_holder_kind") or "entity")
                dest_id = str(change["dest_holder_id"])
                if not _holder_exists(conn, dest_kind, dest_id, save_id=save_id):
                    return False, f"Unknown destination holder: {dest_kind}:{dest_id}"
                change["dest_holder_kind"] = dest_kind
                change["dest_holder_id"] = dest_id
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
            if dest_depth + 1 + extra > MAX_NEST_DEPTH:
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


def handle_inventory_changes(raw_changes: Any, ctx: Any) -> None:
    """Slot handler for axiom.turn:output_fields 'inventory_changes'."""
    if not isinstance(raw_changes, list):
        return
    db_path = getattr(ctx, "db_path", "")
    save_id = getattr(ctx, "save_id", "")
    default_player = getattr(ctx, "player_entity_id", "player")

    rejections: list[str] = []
    # (change to apply, its public form): each change is validated against the
    # state before the turn; the event is written only once it is really applied.
    valid_changes: list[tuple[dict[str, Any], dict[str, Any]]] = []
    placed: set[tuple[str, str]] = set()
    for raw_change in raw_changes:
        if not isinstance(raw_change, dict):
            continue
        change = {k: v for k, v in raw_change.items() if not str(k).startswith("_")}  # "_": ours only
        valid, reason = validate_inventory_change(db_path, save_id, change, default_player, placed)
        if valid:
            if change["action"] == "add" and change["holder_kind"] == "location":
                placed.add((change["item_id"], str(change["holder_id"])))
            clean_change = {k: v for k, v in change.items() if not str(k).startswith("_")}
            ctx.inventory_changes.append(clean_change)
            valid_changes.append((dict(change), clean_change))
        else:
            msg = f"Inventory change rejected: {reason}"
            rejections.append(msg)
            logger.debug("[axiom.inventory] Change rejected: %s (%s)", change, reason)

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
        queue = getattr(ctx, "queue_correction", None)
        if callable(queue):
            queue("; ".join(rejections))


_MAX_WORLD_OBJECTS = 30


def _objects_of_the_world(db_path: str) -> str:
    """The objects written by the universe or by a mod (those born in play have no description)."""
    with get_connection(db_path) as conn:
        rows = conn.execute(
            "SELECT item_id, name, description FROM Item_Definitions WHERE description != '' "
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
        parts = []
        if text and text.strip() != "(empty)":
            parts.append(f"INVENTORY (nested: on person / in containers / at locations):\n{text}")
        objects = _objects_of_the_world(db_path)
        if objects:
            parts.append("OBJECTS OF THIS WORLD (they exist somewhere; bring one in when the story calls for "
                         f"it, under its item_id):\n{objects}")
        if parts:
            return {"position": "system", "text": "\n\n".join(parts), "depth": 4}
    except Exception as err:
        logger.debug("[axiom.inventory] Error building prompt section: %s", err)
    return None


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
        },
    )
    ctx.contribute_slot("axiom.turn:prompt_sections", build_inventory_prompt_section)

    # Contribute sidebar widget to axiom.ui.qt
    try:
        from mods.axiom.inventory.ui.inventory_view import InventoryTreeView
        ctx.contribute_slot("axiom.ui.qt:sidebar_widget", InventoryTreeView)
    except Exception as exc:
        logger.debug("[axiom.inventory] Could not load InventoryTreeView: %s", exc)

