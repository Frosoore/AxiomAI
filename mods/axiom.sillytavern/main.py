"""mods/axiom.sillytavern/main.py

Implementation of official SillyTavern character card importer mod for Axiom AI.
Provides character data extraction from SillyTavern PNG and JSON cards,
and exposes the 'sillytavern' service.
"""

from __future__ import annotations

import base64
import json
from pathlib import Path
from typing import Any

from axiom.kernel.context import ModContext
from axiom.logger import logger


DEFAULT_PROMPT = (
    "You are the Game Master and the characters of this world. "
    "You MUST NOT act, speak, or think for the User/Player. "
    "Wait for the User input."
)
#: About 1,500 tokens of lore.
SHORT_BOOK_CHARS = 6000


def parse_st_card(filepath: str | Path) -> dict:
    """Extract character data from a SillyTavern character card (PNG or JSON).

    Args:
        filepath: Path to the .png or .json file.

    Returns:
        A dictionary containing the parsed character data.

    Raises:
        ValueError: If file format is unsupported, metadata is missing, or JSON is invalid.
    """
    path = Path(filepath)
    ext = path.suffix.lower()

    if ext == ".json":
        try:
            with path.open("r", encoding="utf-8-sig") as f:
                data = json.load(f)
                return _clean_card(_card_of(data))
        except Exception as exc:
            raise ValueError(f"Failed to parse JSON card: {exc}") from exc

    elif ext == ".png":
        try:
            from PIL import Image
        except ImportError as exc:
            raise ValueError(
                "Pillow (PIL) is required to import PNG SillyTavern cards. "
                "Install Pillow or import a .json card instead."
            ) from exc
        try:
            with Image.open(path) as img:
                info = img.info
                # V3 cards may carry only the "ccv3" chunk.
                chara_base64 = info.get("ccv3") or info.get("chara")

                if not chara_base64:
                    raise ValueError("PNG does not contain 'chara' metadata (Not a valid ST card).")

                decoded_bytes = base64.b64decode(chara_base64)
                data = json.loads(decoded_bytes.decode("utf-8"))

                return _clean_card(_card_of(data))

        except Exception as exc:
            raise ValueError(f"Failed to extract/parse metadata from PNG: {exc}") from exc

    else:
        raise ValueError(f"Unsupported file extension: {ext}")


def _card_of(data: object) -> object:
    """The card itself: V2 and V3 files hold it under "data"."""
    return data["data"] if isinstance(data, dict) and isinstance(data.get("data"), dict) else data


def _clean_card(card: dict) -> dict:
    """The card with texts where texts are expected (many cards hold nulls or numbers) and
    ``{{char}}`` replaced. ``{{user}}`` waits for the player's name."""
    from axiom.prompts import substitute_macros

    if not isinstance(card, dict) or not any(str(card.get(key) or "").strip() for key in ("name", "description", "first_mes")):
        raise ValueError("This file is not a character card: no name, description or first message.")
    card = dict(card)
    name = card["name"] = str(card.get("name") or "").strip() or "Unknown Character"

    def text(value: object) -> str:
        return substitute_macros(str(value), char_name=name, user_name=None) if value is not None else ""

    for key in ("description", "personality", "scenario", "first_mes", "mes_example", "system_prompt"):
        card[key] = text(card.get(key))
    # {{original}} stands for the app's own narrator instruction, and the card's
    # "post history" reminder would otherwise be lost.
    prompt = card["system_prompt"].strip()
    reminder = text(card.get("post_history_instructions")).replace("{{original}}", "").strip()
    if reminder:
        prompt = f"{prompt or DEFAULT_PROMPT}\n\n{reminder}"
    card["system_prompt"] = prompt.replace("{{original}}", DEFAULT_PROMPT)
    greetings = card.get("alternate_greetings")
    card["alternate_greetings"] = [
        text(g.get("message") if isinstance(g, dict) else g) for g in greetings or []
    ] if isinstance(greetings, list) else []
    book = card.get("character_book")
    entries = book.get("entries") if isinstance(book, dict) else None
    entries = list(entries.values()) if isinstance(entries, dict) else entries
    clean = []
    for entry in entries if isinstance(entries, list) else []:
        if isinstance(entry, dict):
            keys = entry.get("keys")
            if entry.get("enabled") is False or entry.get("disable") is True:
                continue
            clean.append({
                **entry,
                "name": text(entry.get("name") or entry.get("comment")),
                "content": text(entry.get("content")),
                "keys": [text(k) for k in (keys if isinstance(keys, list) else [keys]) if k],
            })
    # A short lore book is sent whole: its keywords alone miss "her gull" for "Old Tom",
    # or a French player for English keywords. A long one keeps its keywords, except
    # the entries its author marked "constant".
    short = sum(len(e["content"]) for e in clean) <= SHORT_BOOK_CHARS
    for entry in clean:
        entry["constant"] = short or entry.get("constant") is True
    card["character_book"] = {"entries": clean}
    return card


def import_card(filepath: str | Path, dest_dir: str | Path) -> Path:
    """Make a universe of a character card. Returns its database (nothing stays on failure).

    No game is created: a new game starts on the card's first message, with the name of the
    player, and offers the other greetings.
    """
    import uuid
    from contextlib import closing

    from axiom.library import universe_name_taken
    from axiom.schema import create_universe_db, get_connection

    data = parse_st_card(filepath)
    name = data["name"]
    safe = "".join(c if c.isalnum() or c in "_ " else "_" for c in name).strip()
    safe = safe.encode("utf-8")[:80].decode("utf-8", errors="ignore").strip() or "card"
    dest_dir = Path(dest_dir)
    dest_dir.mkdir(parents=True, exist_ok=True)
    folder_name, n = f"ST_{safe}", 0
    while universe_name_taken(dest_dir, folder_name):
        n += 1
        folder_name = f"ST_{safe}_{n}"
    db_path = dest_dir / f"{folder_name}.db"

    lore = "\n\n".join(
        f"### {title}\n{data[key]}" for title, key in
        (("Description", "description"), ("Personality", "personality"), ("Scenario", "scenario")) if data[key].strip()
    )
    greetings = [g.strip() for g in (data["first_mes"], *data["alternate_greetings"]) if g.strip()]
    meta = {
        "universe_name": name,
        "system_prompt": data["system_prompt"].strip() or DEFAULT_PROMPT,
        "global_lore": lore,
        "first_message": "\n\n---VARIANT---\n\n".join(greetings),
    }
    entries = [("Example Messages", name, "", data["mes_example"])] + [
        ("Constant" if e["constant"] else "SillyTavern", e["name"] or "Lore Entry", ", ".join(e["keys"]), e["content"])
        for e in data["character_book"]["entries"]
    ]
    try:
        create_universe_db(str(db_path))
        with closing(get_connection(str(db_path))) as conn, conn:
            conn.executemany("INSERT OR REPLACE INTO Universe_Meta (key, value) VALUES (?, ?);", meta.items())
            conn.execute(
                "INSERT INTO Entities (entity_id, entity_type, name, description) VALUES (?, 'npc', ?, ?);",
                (safe.replace(" ", "_").lower(), name, data["description"]),
            )
            conn.executemany(
                "INSERT INTO Lore_Book (entry_id, category, name, keywords, content) VALUES (?, ?, ?, ?, ?);",
                [(str(uuid.uuid4()), *entry) for entry in entries if entry[3].strip()],
            )
    except BaseException:
        db_path.unlink(missing_ok=True)
        raise
    return db_path


class SillyTavernService:
    """Public service provided by the axiom.sillytavern mod."""

    def __init__(self, ctx: ModContext) -> None:
        self._ctx = ctx

    def parse_card(self, filepath: str | Path) -> dict:
        """Parse card using mod parser."""
        return parse_st_card(filepath)

    def import_card(self, filepath: str | Path, dest_dir: str | Path) -> Path:
        """Make a universe of a card (see `import_card`)."""
        return import_card(filepath, dest_dir)

    def is_available(self) -> bool:
        """Return True if the service is active."""
        return True


_service_instance: SillyTavernService | None = None


def get_service() -> SillyTavernService | None:
    """Return active SillyTavernService instance if mod is loaded."""
    from axiom.kernel.registry import get_active_registry
    reg = get_active_registry()
    if reg is not None:
        svc = reg.get_service("sillytavern")
        if svc is not None:
            return svc
    return _service_instance


def init(ctx: ModContext) -> None:
    """Mod entry point."""
    global _service_instance
    service = SillyTavernService(ctx)
    _service_instance = service
    ctx.register_service("sillytavern", service)
    def _clear() -> None:
        global _service_instance
        if _service_instance is service:
            _service_instance = None
    ctx.on_cleanup(_clear)
    logger.info("Mod 'axiom.sillytavern' initialized successfully.")
