"""axiom.populate — LLM universe authoring.

The seven Creator Studio "Populate" generators, engine-side: each one reads
the universe context from the `.db`, queries the extraction LLM and inserts
the new content **idempotently** (already-known ids/names are skipped).
After every write, the text source of a folder universe is resynchronised
(the text stays the source of truth).

Zero Qt dependency. The LLM is injectable (`llm=`) for tests and
composition; by default it is built from the user config with the extraction
model. Progress messages go through `on_status` (optional callback) — the Qt
tasks plug it into their signals.

`populate_entities` specificity (TICKET-031): the context is processed in
chunks and each chunk is **committed immediately** — an LLM failure
mid-batch (429 quota exhausted despite the backend retries) keeps the work
already done, and re-running resumes where it stopped.
"""

from __future__ import annotations

import json
import re
import threading
import unicodedata
import uuid
from typing import Any, Callable

from axiom.backends.base import GenerationCancelled, LLMBackend, LLMConnectionError
from axiom.db_helpers import resolve_location_id
from axiom.logger import logger
from axiom.schema import get_connection

StatusCallback = Callable[[str], None]


def _noop_status(_msg: str) -> None:
    pass


def _hook_llm(llm: LLMBackend, on_status: StatusCallback,
              cancel: "threading.Event | None") -> LLMBackend:
    """Branche les hooks TICKET-033 (progression + annulation) sur le backend."""
    llm.on_status = on_status if on_status is not _noop_status else None
    llm.cancel_event = cancel
    return llm


def _default_llm() -> LLMBackend:
    from axiom.config import load_config, resolve_extraction_model
    from axiom.session import resolve_llm_backend  # axiom.providers only (M8)

    cfg = load_config()
    return resolve_llm_backend(cfg, model_override=resolve_extraction_model(cfg))


#: What each target reads was written by the ones before it.
POPULATE_ORDER = ("meta", "stats", "lore", "map", "entities", "rules", "events")


def ordered_targets(targets: "list[str] | tuple[str, ...]") -> list[str]:
    """The targets without repeats, in the order that lets each one use the others' work."""
    known = [t for t in POPULATE_ORDER if t in targets]
    return known + [t for t in dict.fromkeys(targets) if t not in known]


def _stat_defs(conn: Any) -> list[dict]:
    defs = []
    for r in conn.execute("SELECT stat_id, name, description, value_type, parameters FROM Stat_Definitions;"):
        try:
            params = json.loads(r[4]) if r[4] else {}
        except (json.JSONDecodeError, TypeError):
            params = {}
        defs.append({"stat_id": r[0], "name": r[1], "description": r[2], "value_type": r[3],
                     "parameters": params if isinstance(params, dict) else {}})
    return defs


def _stat_line(stat: dict) -> str:
    params = stat["parameters"]
    if stat["value_type"] == "categorical":
        options = params.get("options") or []
        scale = "one of: " + ", ".join(map(str, options)) if options else "a word"
    else:
        scale = f"number from {params.get('min', 0)} to {params.get('max', 'no limit')}"
    return f'- "{stat["name"]}" ({scale}): {stat["description"]}'


def _stat_value(stat: dict, value: Any) -> str | None:
    """A value this stat can hold, None when the AI gave something else."""
    params = stat["parameters"]
    if isinstance(value, bool) or not isinstance(value, (str, int, float)):
        return None
    if stat["value_type"] == "categorical":
        options = [str(o) for o in params.get("options") or []]
        text = str(value).strip()
        if not options:
            return text or None
        return next((o for o in options if o.lower() == text.lower()), None)
    try:
        number = float(value)
        if params.get("min") is not None:
            number = max(number, float(params["min"]))
        if params.get("max") is not None:
            number = min(number, float(params["max"]))
    except (TypeError, ValueError):
        return None
    from axiom.textfmt import fmt_num
    return fmt_num(number)


def _start_clock(conn: Any) -> tuple[int, int]:
    from axiom.universe_format import calendar_from_meta

    row = conn.execute("SELECT value FROM Universe_Meta WHERE key = 'calendar_config';").fetchone()
    try:
        cal = calendar_from_meta(row[0]) if row and row[0] else {}
        return int(cal.get("start_hour", 0)), int(cal.get("start_minute", 0))
    except (TypeError, ValueError):
        return 0, 0


def _world_context(db_path: str) -> str:
    """What the universe already holds, so that a new part fits the others."""
    def cut(text: Any, size: int) -> str:
        text = " ".join(str(text or "").split())
        return text if len(text) <= size else text[:size].rsplit(" ", 1)[0] + "…"

    with get_connection(db_path) as conn:
        meta = dict(conn.execute("SELECT key, value FROM Universe_Meta;").fetchall())
        blocks = [("NAME", meta.get("universe_name")), ("LORE", meta.get("global_lore")),
                  ("OPENING OF THE STORY (what the player reads first)", cut(meta.get("first_message"), 1500))]
        hour, minute = _start_clock(conn)
        blocks.append(("CLOCK WHEN THE STORY STARTS", f"{hour:02d}:{minute:02d}"))
        blocks.append(("STATS", "\n".join(map(_stat_line, _stat_defs(conn)))))
        for title, size, query in (
            ("LORE BOOK", 500, "SELECT name || ' (' || COALESCE(category, '') || ')', content FROM Lore_Book"),
            ("PLACES (id: name)", 120, "SELECT location_id || ': ' || name || ' (' || scale || ')', description FROM Locations"),
            ("CHARACTERS AND FACTIONS", 200, "SELECT name || ' (' || entity_type || ')', description FROM Entities "
                                             "WHERE COALESCE(entity_role, entity_type) != 'player' AND is_active = 1"),
        ):
            rows = conn.execute(f"{query} ORDER BY rowid LIMIT 40;").fetchall()
            blocks.append((title, "\n".join(f"- {r[0]} — {cut(r[1], size)}" for r in rows)))
    return "\n\n".join(f"[{title}]\n{text}" for title, text in blocks if text)


def _ask(llm: LLMBackend, prompt: Any) -> Any:
    """The JSON of the answer, asked a second time when there was none."""
    data = llm.complete(prompt, response_format="json").tool_call
    return data if data is not None else llm.complete(prompt, response_format="json").tool_call


def _sync_source(db_path: str) -> None:
    """TICKET-027 : univers-dossier → l'arbo texte reste la vérité."""
    from axiom.library import sync_source_if_any

    sync_source_if_any(db_path)


def _entries(batch: Any, **defaults: Any) -> list[dict]:
    """The usable entries of an AI answer: dicts whose fields have the kind of their default.

    An AI may answer null, a sentence where a number is expected, or a bare string in the
    list: stored as is, such a value makes a universe that no longer compiles.
    """
    entries = []
    for raw in batch if isinstance(batch, list) else []:
        if not isinstance(raw, dict):
            continue
        entry = dict(raw)
        for key, default in defaults.items():
            value = entry.get(key)
            if isinstance(default, str):
                if isinstance(value, list) and all(isinstance(v, str) for v in value):
                    value = ", ".join(value)
                usable = isinstance(value, (str, int, float)) and not isinstance(value, bool)
                entry[key] = str(value).strip() if usable else default
            elif isinstance(default, int):
                try:
                    entry[key] = int(float(value))
                except (TypeError, ValueError, OverflowError):
                    entry[key] = default
            elif not isinstance(value, type(default)):
                entry[key] = default
        entries.append(entry)
    return entries


def _safe_id(raw: str) -> str:
    plain = "".join(c for c in unicodedata.normalize("NFKD", raw.lower()) if not unicodedata.combining(c))
    out = re.sub(r"[^a-z0-9]", "_", plain)
    return re.sub(r"_+", "_", out).strip("_")


def entity_id_for(name: str) -> str:
    """Stable id derived from an entity name.

    A 100% non-Latin name (Cyrillic, CJK…) would yield an empty `_safe_id` —
    the entity would then be silently skipped. **Deterministic** fallback (hash
    of the name): the Populate idempotency (re-run = resume, known ids skipped)
    requires ids that are stable from one run to the next.
    """
    sid = _safe_id(name)
    if sid:
        return sid
    import hashlib

    return "ent_" + hashlib.sha1(name.strip().lower().encode("utf-8")).hexdigest()[:12]


# ---------------------------------------------------------------------------
# Générateurs
# ---------------------------------------------------------------------------

def _set_start_clock(conn: Any, hour: int, minute: int) -> None:
    """The clock of the game starts at the hour of the opening. A clock set by the author stays."""
    from axiom.universe_format import calendar_from_meta, calendar_to_meta

    if _start_clock(conn) != (0, 0):
        return
    row = conn.execute("SELECT value FROM Universe_Meta WHERE key = 'calendar_config';").fetchone()
    calendar = {**calendar_from_meta(row[0] if row and row[0] else "{}"), "start_hour": hour, "start_minute": minute}
    conn.execute("INSERT OR REPLACE INTO Universe_Meta (key, value) VALUES ('calendar_config', ?);",
                 (calendar_to_meta(calendar),))


def populate_meta(
    db_path: str,
    mode: str = "auto",
    custom_text: str | None = None,
    llm: LLMBackend | None = None,
    on_status: StatusCallback = _noop_status,
    cancel: "threading.Event | None" = None,
) -> bool:
    """Refine the metadata (name, global lore, system prompt, first message)."""
    from axiom.prompts import build_populate_meta_prompt

    on_status("Initializing AI backend...")
    if llm is None:
        try:
            llm = _default_llm()
        except Exception as exc:  # parité historique : échec de config non fatal
            logger.error(f"[POPULATE_META] Failed to build LLM backend: {exc}")
            return False
    llm = _hook_llm(llm, on_status, cancel)

    with get_connection(db_path) as conn:
        current_meta = dict(conn.execute("SELECT key, value FROM Universe_Meta;").fetchall())

    on_status("Refining universe metadata...")
    prompt = build_populate_meta_prompt(
        current_meta, custom_instruction=custom_text if mode == "custom" else None)
    data = _ask(llm, prompt)
    texts = {
        key: data[key].strip()
        for key in ("universe_name", "global_lore", "system_prompt", "first_message")
        if isinstance(data.get(key), str) and data[key].strip()  # null or "" must not erase a text
    } if isinstance(data, dict) else {}
    if not texts:
        return False
    clock = re.fullmatch(r"(\d{1,2})[:hH](\d{2})", str(data.get("start_time") or "").strip())

    with get_connection(db_path) as conn:
        for key, text in texts.items():
            conn.execute("INSERT OR REPLACE INTO Universe_Meta (key, value) VALUES (?, ?);", (key, text))
        if clock and "first_message" in texts and int(clock[1]) < 24 and int(clock[2]) < 60:
            _set_start_clock(conn, int(clock[1]), int(clock[2]))
        conn.commit()
    _sync_source(db_path)
    on_status("Metadata refinement complete.")
    return True


def populate_stats(
    db_path: str,
    mode: str = "auto",
    custom_text: str | None = None,
    llm: LLMBackend | None = None,
    on_status: StatusCallback = _noop_status,
    cancel: "threading.Event | None" = None,
) -> int:
    """Generate stat definitions. Returns the number inserted."""
    from axiom.prompts import build_populate_stats_prompt

    llm = _hook_llm(llm or _default_llm(), on_status, cancel)
    with get_connection(db_path) as conn:
        existing_stats = [r[0] for r in conn.execute("SELECT name FROM Stat_Definitions;")]
    global_lore = _world_context(db_path)

    on_status("Generating stat definitions...")
    prompt = build_populate_stats_prompt(
        global_lore, existing_stats,
        custom_instruction=custom_text if mode == "custom" else None)
    data = _ask(llm, prompt)

    # Heuristic: support both wrapped and raw lists
    batch = data if isinstance(data, list) else (
        data.get("stats", []) if isinstance(data, dict) else [])
    if not batch:
        return 0

    inserted = 0
    with get_connection(db_path) as conn:
        # Deux noms différents peuvent produire le même id via _safe_id
        # (« Force! » / « Force? ») : stat_id est PRIMARY KEY, on désambiguïse.
        existing_ids = {r[0] for r in conn.execute("SELECT stat_id FROM Stat_Definitions;")}
        known = {n.strip().lower() for n in existing_stats}
        for s in _entries(batch, name="", description="", value_type="numeric", parameters={}):
            name = s["name"]
            if not name or name.lower() in known:
                continue
            stat_id = _safe_id(name) or uuid.uuid4().hex[:8]
            if stat_id in existing_ids:
                stat_id = f"{stat_id}_{uuid.uuid4().hex[:6]}"
            existing_ids.add(stat_id)
            conn.execute(
                "INSERT INTO Stat_Definitions (stat_id, name, description, value_type, parameters) "
                "VALUES (?, ?, ?, ?, ?);",
                (stat_id, name, s["description"], s["value_type"],
                 json.dumps({k: v for k, v in s["parameters"].items() if v is not None})))
            known.add(name.lower())
            inserted += 1
        conn.commit()
    _sync_source(db_path)
    on_status(f"Stats generation complete: {inserted} added.")
    return inserted


def _normalize_conditions(conditions: Any) -> dict:
    """Coerce LLM output into the {"operator", "clauses"} shape the rules engine expects."""
    if isinstance(conditions, dict) and "operator" in conditions:
        return conditions
    if isinstance(conditions, list):
        return {"operator": "AND", "clauses": conditions}
    if isinstance(conditions, dict):
        return {"operator": "AND", "clauses": [conditions]}
    return {"operator": "AND", "clauses": []}


def _labels(rules: list[dict]) -> set[str]:
    """Names of the labels (not stats of the universe) that the actions of these rules write."""
    return {str(a["stat"]).strip().lower() for r in rules if isinstance(r.get("actions"), list)
            for a in r["actions"] if isinstance(a, dict) and a.get("stat") and a.get("type") in ("stat_set", "set_status")}


def _opposite(node: dict) -> dict:
    if "clauses" in node:
        return {"operator": "OR" if node["operator"] == "AND" else "AND", "clauses": [_opposite(c) for c in node["clauses"]]}
    swap = {"<=": ">", ">": "<=", ">=": "<", "<": ">=", "==": "!=", "!=": "=="}
    return {**node, "comparator": swap[node["comparator"]]}


def _usable_rules(rule: dict, stats: dict[str, dict], labels: set[str]) -> list[dict]:
    """The rule as the engine reads it, with the one that lifts its label. Empty when it could never
    fire, would always fire or would stop the turn: unknown stat, number out of the scale, word
    compared with <=."""
    clauses = 0
    back: dict[tuple[str, str], str] = {}  # label written -> label that follows it
    pushed: set[tuple[str, bool]] = set()  # stat, True when the rule waits for it to rise

    def check(node: Any) -> dict:
        nonlocal clauses
        if "clauses" in node:
            operator = str(node.get("operator") or "AND").upper()
            if operator not in ("AND", "OR") or not node["clauses"]:
                raise ValueError("empty group")
            return {"operator": operator, "clauses": [check(c) for c in node["clauses"]]}
        comparator, value, key = node["comparator"], node["value"], str(node["stat"]).strip().lower()
        if key not in stats and key in labels and comparator in ("==", "!="):
            clauses += 1
            return {"stat": str(node["stat"]).strip(), "comparator": comparator, "value": str(value)}
        stat = stats[key]
        if stat["value_type"] == "categorical":
            value = _stat_value(stat, value)
            if value is None or comparator not in ("==", "!="):
                raise ValueError("word stat")
        else:
            value, wanted = float(value), float(value)
            if comparator not in ("<=", ">=", "==", "!=", "<", ">") or float(_stat_value(stat, value) or "nan") != wanted:
                raise ValueError("out of the scale")
        clauses += 1
        if comparator[0] in "<>":
            pushed.add((stat["name"], comparator[0] == ">"))
        return {"stat": stat["name"], "comparator": comparator, "value": value}

    try:
        conditions = check(_normalize_conditions(rule.get("conditions")))
        actions = []
        for action in rule["actions"]:
            kind, stat = action.get("type"), stats.get(str(action.get("stat") or "").strip().lower())
            if kind == "stat_change" and stat and stat["value_type"] != "categorical":
                delta = float(action["delta"] if action.get("delta") is not None else action["value"])
                if (stat["name"], delta > 0) not in pushed:  # else a fall that nothing can stop
                    actions.append({"type": kind, "stat": stat["name"], "delta": delta})
            elif kind in ("stat_set", "set_status") and stat:
                value = _stat_value(stat, action["value"])
                if value is not None:
                    actions.append({"type": "stat_set", "stat": stat["name"], "value": value})
            elif kind in ("stat_set", "set_status") and action.get("stat") and str(action.get("value") or "").strip():
                actions.append({"type": "set_status", "stat": str(action["stat"]), "value": str(action["value"])})
                back[str(action["stat"]), str(action["value"])] = str(action.get("back_to") or "").strip()
            elif kind == "trigger_event" and action.get("event"):
                actions.append(action)
    except (KeyError, TypeError, ValueError, AttributeError):
        return []
    if not clauses or not actions:
        return []
    rules = [{**rule, "conditions": conditions, "actions": actions}]
    for n, ((label, value), after) in enumerate((k, v) for k, v in back.items() if v and v != k[1]):
        # A label stays until a rule replaces it: without this one, "dying" would last for ever.
        rules.append({**rule, "rule_id": f"{rule['rule_id']}_end{n or ''}", "conditions": {"operator": "AND", "clauses": [
            {"stat": label, "comparator": "==", "value": value}, _opposite(conditions)]},
            "actions": [{"type": "set_status", "stat": label, "value": after}]})
    return rules


def populate_rules(
    db_path: str,
    mode: str = "auto",
    custom_text: str | None = None,
    llm: LLMBackend | None = None,
    on_status: StatusCallback = _noop_status,
    cancel: "threading.Event | None" = None,
) -> int:
    """Generate game rules. Returns the number inserted."""
    from axiom.prompts import build_populate_rules_prompt

    llm = _hook_llm(llm or _default_llm(), on_status, cancel)
    with get_connection(db_path) as conn:
        stats = _stat_defs(conn)
        rules = conn.execute("SELECT rule_id, conditions, actions FROM Rules;").fetchall()
        start = dict(conn.execute(
            "SELECT s.stat_key, s.stat_value FROM Entity_Stats s JOIN Entities e USING (entity_id) "
            "WHERE COALESCE(e.entity_role, e.entity_type) = 'player';").fetchall())
    if not stats:
        on_status("No stats yet: a rule needs at least one. Generate the stats first.")
        return 0
    existing_rules = [r[0] for r in rules]
    global_lore = _world_context(db_path)

    on_status("Generating game rules...")
    prompt = build_populate_rules_prompt(
        global_lore, [_stat_line(s) for s in stats], [f"{r[0]}: if {r[1]} then {r[2]}" for r in rules],
        custom_instruction=custom_text if mode == "custom" else None)
    data = _ask(llm, prompt)

    batch = data if isinstance(data, list) else (
        data.get("rules", []) if isinstance(data, dict) else [])
    if not batch:
        return 0

    from axiom.rules import RulesEngine

    inserted = 0
    by_name = {key.lower(): s for s in stats for key in (s["stat_id"], s["name"])}
    with get_connection(db_path) as conn:
        entity_ids = {r[0] for r in conn.execute("SELECT entity_id FROM Entities;")}
        answers = _entries(batch, rule_id="", priority=0, actions=[], target_entity="*")
        labels = _labels(answers + [{"actions": json.loads(r[2] or "[]")} for r in rules])
        kept: list[dict] = []
        for raw in answers:
            raw["rule_id"] = raw["rule_id"] or uuid.uuid4().hex[:8]
            if raw["target_entity"] not in entity_ids:
                raw["target_entity"] = "*"
            usable = _usable_rules(raw, by_name, labels)
            # Already true for the player at the first turn: a punishment nobody earned.
            if usable and not (start and RulesEngine([{**usable[0], "target_entity": "*"}]).evaluate("player", start)):
                kept += usable
            else:
                logger.info("[POPULATE_RULES] Rule left out (unusable, or true from the start): %s", raw)
        for r in kept:
            rule_id = r["rule_id"]
            if rule_id in existing_rules:
                continue
            conn.execute(
                "INSERT INTO Rules (rule_id, priority, conditions, actions, target_entity) "
                "VALUES (?, ?, ?, ?, ?);",
                (rule_id, r["priority"], json.dumps(r["conditions"]),
                 json.dumps(r["actions"]), r["target_entity"] or "*"))
            existing_rules.append(rule_id)
            inserted += 1
        conn.commit()
    _sync_source(db_path)
    on_status(f"Rules generation complete: {inserted} added.")
    return inserted


def populate_events(
    db_path: str,
    mode: str = "auto",
    custom_text: str | None = None,
    llm: LLMBackend | None = None,
    on_status: StatusCallback = _noop_status,
    cancel: "threading.Event | None" = None,
) -> int:
    """Schedule world events. Returns the number inserted."""
    from axiom.prompts import build_populate_events_prompt

    llm = _hook_llm(llm or _default_llm(), on_status, cancel)
    with get_connection(db_path) as conn:
        existing_events = [f"{r[0]} (minute {r[1]})" for r in conn.execute(
            "SELECT title, trigger_minute FROM Scheduled_Events ORDER BY trigger_minute;")]
    global_lore = _world_context(db_path)

    on_status("Scheduling world events...")
    prompt = build_populate_events_prompt(
        global_lore, existing_events,
        custom_instruction=custom_text if mode == "custom" else None)
    data = _ask(llm, prompt)

    batch = data if isinstance(data, list) else (
        data.get("events", []) if isinstance(data, dict) else [])
    if not batch:
        return 0

    inserted = 0
    with get_connection(db_path) as conn:
        # event_id est PRIMARY KEY : si le LLM repropose un titre existant
        # (la liste passée au prompt n'est qu'indicative), on saute la ligne
        # au lieu de crasher en IntegrityError (idempotence, TICKET-035).
        existing_ids = {r[0] for r in conn.execute("SELECT event_id FROM Scheduled_Events;")}
        titles = {str(r[0]).strip().lower() for r in conn.execute("SELECT title FROM Scheduled_Events;")}
        for ev in _entries(batch, event_id="", title="Event", description="", trigger_minute=-1):
            event_id = ev["event_id"] or _safe_id(ev["title"]) or uuid.uuid4().hex[:8]
            # Without a readable time an event would fire at the first turn.
            if event_id in existing_ids or ev["title"].lower() in titles or ev["trigger_minute"] < 0:
                continue
            titles.add(ev["title"].lower())
            conn.execute(
                "INSERT INTO Scheduled_Events (event_id, title, description, trigger_minute) "
                "VALUES (?, ?, ?, ?);",
                (event_id, ev["title"], ev["description"],
                 ev["trigger_minute"]))
            existing_ids.add(event_id)
            inserted += 1
        conn.commit()
    _sync_source(db_path)
    return inserted


def populate_entities(
    db_path: str,
    mode: str = "auto",
    custom_text: str | None = None,
    llm: LLMBackend | None = None,
    on_status: StatusCallback = _noop_status,
    cancel: "threading.Event | None" = None,
) -> int:
    """Generate NPCs/factions from the context (or a free-form instruction).

    The context is split into chunks (global lore + each lore entry); each
    chunk is inserted and **committed immediately** (TICKET-031): an LLM
    failure mid-batch keeps the work already done, re-running resumes
    (existing ids are skipped). Returns the number inserted.
    """
    from axiom.prompts import build_populate_prompt

    on_status("Initializing AI backend...")
    llm = _hook_llm(llm or _default_llm(), on_status, cancel)

    # 1. Gather context
    on_status("Gathering context...")
    with get_connection(db_path) as conn:
        meta = dict(conn.execute("SELECT key, value FROM Universe_Meta;").fetchall())
        lore_rows = conn.execute("SELECT name, content, category FROM Lore_Book;").fetchall()
        stat_defs = _stat_defs(conn)
        places = {r[0]: f"{r[1]} ({r[2]})" for r in conn.execute("SELECT location_id, name, scale FROM Locations;")}
        ent_rows = conn.execute("SELECT entity_id, name FROM Entities;").fetchall()
        existing_ids = {str(r[0]).lower() for r in ent_rows}
        existing_names = [str(r[1]) for r in ent_rows if r[1]]

    # 2. Prepare chunks
    chunks: list[str] = []
    if mode == "custom" and custom_text:
        chunks.append(_world_context(db_path))
    else:
        global_lore = meta.get("global_lore", "").strip()
        if global_lore:
            chunks.append(f"=== GLOBAL WORLD LORE ===\n{global_lore}")
        for name, content, cat in lore_rows:
            cat = cat or "General"
            chunks.append(f"=== CATEGORY: {cat} ===\n### Name: {name}\n{content}")
    if not chunks:
        chunks = ["(No context found)"]

    # 3. Process each chunk — insertion COMMITÉE par chunk (TICKET-031).
    valid_stats = {key.lower(): s for s in stat_defs for key in (s["stat_id"], s["name"])}
    inserted_count = 0

    for i, chunk in enumerate(chunks):
        # TICKET-033 : frontière d'annulation coopérative — les chunks déjà
        # commités restent (même philosophie de reprise que le quota épuisé).
        if cancel is not None and cancel.is_set():
            _sync_source(db_path)
            raise GenerationCancelled(
                f"Populate cancelled ({inserted_count} entity(ies) kept, "
                f"chunk {i + 1}/{len(chunks)})."
            )
        on_status(f"Processing chunk {i + 1}/{len(chunks)}...")
        prompt = build_populate_prompt(
            chunk, existing_names, stat_defs,
            custom_instruction=custom_text if mode == "custom" else None, places=places)
        try:
            data = _ask(llm, prompt)
        except LLMConnectionError as exc:
            if inserted_count:
                _sync_source(db_path)
                raise LLMConnectionError(
                    f"{exc}\n\n[{inserted_count} entity(ies) already inserted before stopping "
                    f"(chunk {i + 1}/{len(chunks)}). Re-running Populate will resume here: "
                    "existing entities are skipped.]"
                ) from exc
            raise

        # Resilient JSON parsing
        batch: Any = []
        if isinstance(data, list):
            batch = data
        elif isinstance(data, dict):
            batch = data["entities"] if "entities" in data else [data]
        if not isinstance(batch, list):
            continue

        with get_connection(db_path) as conn:
            for ent in _entries(batch, name="", entity_type="npc", description="", stats={}, location_id=""):
                name = ent["name"]
                if not name:
                    continue
                eid = entity_id_for(name)
                etype = ent["entity_type"].lower()
                if etype not in ("npc", "faction"):
                    etype = "npc"
                if eid in existing_ids or name in existing_names:
                    continue
                if etype == "npc" and any(_same_person(name, known) for known in existing_names):
                    continue
                from axiom.schema import ensure_entity_type
                ensure_entity_type(conn, etype)
                conn.execute(
                    "INSERT INTO Entities (entity_id, name, entity_type, description, is_active) "
                    "VALUES (?, ?, ?, ?, 1);",
                    (eid, name, etype, ent["description"]))
                existing_ids.add(eid)
                existing_names.append(name)

                for skey, sval in ent["stats"].items():
                    stat = valid_stats.get(str(skey).lower())
                    value = _stat_value(stat, sval) if stat else None
                    if value is not None:
                        conn.execute(
                            "INSERT OR REPLACE INTO Entity_Stats (entity_id, stat_key, stat_value) "
                            "VALUES (?, ?, ?);",
                            (eid, stat["name"], value))
                place = resolve_location_id(db_path, ent["location_id"])  # the AI may give the name
                if etype == "npc" and place in places:
                    conn.execute(
                        "INSERT OR REPLACE INTO Entity_Stats (entity_id, stat_key, stat_value) "
                        "VALUES (?, 'Location', ?);", (eid, place))
                inserted_count += 1
            conn.commit()

    if stat_defs or places:
        on_status("Setting the player's starting point...")
        try:
            _start_player(db_path, llm, stat_defs, places)
        except LLMConnectionError:
            _sync_source(db_path)
            raise
    _sync_source(db_path)
    on_status(f"Entities generation complete: {inserted_count} added.")
    return inserted_count


def _same_person(name: str, known: str) -> bool:
    """« Elara Voss » and « Captain Elara Voss »: one name holds every word of the other."""
    a, b = (set(_safe_id(n).split("_")) - {""} for n in (name, known))
    return len(a) > 1 and len(b) > 1 and (a <= b or b <= a)


def _start_player(db_path: str, llm: LLMBackend, stat_defs: list[dict], places: dict[str, str]) -> None:
    """Give the player's character a place and a value for each stat: without them the game
    keeps neither, no rule ever looks at the player and the first wound is refused."""
    from axiom.prompts import build_populate_player_prompt

    with get_connection(db_path) as conn:
        row = conn.execute("SELECT entity_id FROM Entities WHERE COALESCE(entity_role, entity_type) = 'player' "
                           "LIMIT 1;").fetchone()
        player_id = row[0] if row else "player"
        has = {str(r[0]).lower() for r in conn.execute(
            "SELECT stat_key FROM Entity_Stats WHERE entity_id = ?;", (player_id,))}
    missing = [s for s in stat_defs if not has & {s["name"].lower(), str(s["stat_id"]).lower()}]
    wants_place = bool(places) and "location" not in has
    if not missing and not wants_place:
        return
    data = _ask(llm, build_populate_player_prompt(
        _world_context(db_path), [_stat_line(s) for s in missing], wants_place))
    data = data if isinstance(data, dict) else {}
    given = data.get("stats") if isinstance(data.get("stats"), dict) else {}
    given = {str(k).strip().lower(): v for k, v in given.items()}
    values = {s["name"]: _stat_value(s, given.get(s["name"].lower())) for s in missing}
    place = resolve_location_id(db_path, str(data.get("location_id") or ""))
    if wants_place and place in places:
        values["Location"] = place
    values = {k: v for k, v in values.items() if v is not None}
    if not values:
        return
    with get_connection(db_path) as conn:
        if row is None:  # its name is its id: the player chooses the real one when a game starts
            conn.execute("INSERT INTO Entities (entity_id, name, entity_type, description, is_active) "
                         "VALUES ('player', 'player', 'player', '', 1);")
        conn.executemany("INSERT OR IGNORE INTO Entity_Stats (entity_id, stat_key, stat_value) VALUES (?, ?, ?);",
                         [(player_id, k, v) for k, v in values.items()])
        conn.commit()


def populate_lore(
    db_path: str,
    mode: str = "auto",
    custom_text: str | None = None,
    llm: LLMBackend | None = None,
    on_status: StatusCallback = _noop_status,
    cancel: "threading.Event | None" = None,
) -> int:
    """Extend the Lore Book. Returns the number of inserted entries."""
    from axiom.prompts import build_populate_lore_prompt

    on_status("Initializing AI backend...")
    llm = _hook_llm(llm or _default_llm(), on_status, cancel)
    with get_connection(db_path) as conn:
        existing_entries = [r[0] for r in conn.execute("SELECT name FROM Lore_Book;")]
    global_lore = _world_context(db_path)

    on_status("Generating lore expansion...")
    prompt = build_populate_lore_prompt(
        global_lore, existing_entries,
        custom_instruction=custom_text if mode == "custom" else None)
    data = _ask(llm, prompt)

    batch: Any = []
    if isinstance(data, list):
        batch = data
    elif isinstance(data, dict):
        batch = data.get("lore_entries", [data] if "name" in data else [])
    if not batch:
        on_status("Lore expansion complete: No new entries added.")
        return 0

    inserted = 0
    known = {str(n).strip().lower() for n in existing_entries}
    with get_connection(db_path) as conn:
        for entry in _entries(batch, name="", category="General", content="", keywords=""):
            name = entry["name"]
            if not name or name.lower() in known or not entry["content"]:
                continue
            conn.execute(
                "INSERT INTO Lore_Book (entry_id, category, name, keywords, content) VALUES (?, ?, ?, ?, ?);",
                (uuid.uuid4().hex, entry["category"], name, entry["keywords"],
                 entry["content"]))
            known.add(name.lower())
            inserted += 1
        conn.commit()
    _sync_source(db_path)
    on_status(f"Lore expansion complete: {inserted} entries added.")
    return inserted


def _open_ways(conn: Any) -> int:
    """Link each place that no road joins to the place that holds it. Returns the ways added."""
    rows = conn.execute("SELECT location_id, parent_id, scale FROM Locations ORDER BY rowid;").fetchall()
    group = {r[0]: r[0] for r in rows}

    def find(i: str) -> str:
        while group[i] != i:
            i = group[i]
        return i

    for a, b in conn.execute("SELECT source_id, target_id FROM Location_Connections;"):
        if a in group and b in group:
            group[find(a)] = find(b)
    too_big = {r[0] for r in rows if str(r[2]).lower() in ("universe", "galaxy", "world", "country")}
    added = 0
    for lid, pid, scale in rows:
        if pid in group and pid not in too_big and find(lid) != find(pid):
            km = 0 if str(scale).lower() in ("room", "poi", "building") else 1
            conn.executemany(
                "INSERT OR IGNORE INTO Location_Connections (source_id, target_id, distance_km) VALUES (?, ?, ?);",
                [(lid, pid, km), (pid, lid, km)])
            group[find(lid)] = find(pid)
            added += 1
    return added


def populate_map(
    db_path: str,
    mode: str = "auto",
    custom_text: str | None = None,
    llm: LLMBackend | None = None,
    on_status: StatusCallback = _noop_status,
    cancel: "threading.Event | None" = None,
) -> dict:
    """Extend the map (Locations + Connections). Returns {"added_locs", "added_conns"}."""
    from axiom.prompts import build_populate_map_prompt

    on_status("Initializing AI backend...")
    llm = _hook_llm(llm or _default_llm(), on_status, cancel)
    with get_connection(db_path) as conn:
        existing_locs = [dict(r) for r in conn.execute(
            "SELECT location_id, name, scale FROM Locations;")]
    global_lore = _world_context(db_path)

    on_status("Generating world map expansion...")
    prompt = build_populate_map_prompt(
        global_lore, existing_locs,
        custom_instruction=custom_text if mode == "custom" else None)
    data = _ask(llm, prompt)

    # Extremely robust parsing: search for the first dictionary if a list is returned
    if isinstance(data, list):
        data = next((item for item in data if isinstance(item, dict)), None)
    if not isinstance(data, dict):
        logger.error(f"[POPULATE_MAP] Invalid response format (expected dict): {data}")
        return {"added_locs": 0, "added_conns": 0}

    new_locs = data.get("locations", [])
    new_conns = data.get("connections", [])
    added_locs = 0
    added_conns = 0

    with get_connection(db_path) as conn:
        names = {str(r[0]): str(r[1]) for r in conn.execute("SELECT location_id, name FROM Locations;")}
        existing_ids = set(names)
        by_name = {n.strip().lower(): i for i, n in names.items()}
        renamed: dict[str, str] = {}  # id of the answer -> id in the universe

        parents: dict[str, str] = {}
        for loc in _entries(new_locs, location_id="", name="", scale="zone", parent_id="", description="", x=0, y=0):
            lid = loc["location_id"]
            scale = loc["scale"].lower()
            name = loc["name"] or names.get(lid) or scale.capitalize()
            if not lid:
                continue
            if loc["name"] and name.lower() in by_name:  # the same place, perhaps under another id
                renamed[lid] = by_name[name.lower()]
                continue
            if lid in existing_ids:
                if names[lid].lower() == name.lower():
                    continue
                # "zone_001" again, for another place
                renamed[lid] = lid = f"{_safe_id(name) or lid}_{uuid.uuid4().hex[:4]}"
            names[lid] = name
            by_name[name.lower()] = lid
            parents[lid] = loc["parent_id"]
            conn.execute(
                "INSERT INTO Locations (location_id, name, scale, parent_id, description, x, y) "
                "VALUES (?, ?, ?, NULL, ?, ?, ?);",
                (lid, name, scale, loc["description"], loc["x"], loc["y"]))
            existing_ids.add(lid)
            added_locs += 1

        # Once every place exists: an AI may name a parent after its child, or an unknown one.
        for lid, pid in parents.items():
            pid = renamed.get(pid, pid)
            if pid in existing_ids and pid != lid:
                conn.execute("UPDATE Locations SET parent_id = ? WHERE location_id = ?;", (pid, lid))

        for c in _entries(new_conns, source_id="", target_id="", distance_km=10):
            src, tgt = (renamed.get(i, i) for i in (c["source_id"], c["target_id"]))
            if not src or not tgt or src == tgt:
                continue
            if src not in existing_ids or tgt not in existing_ids:
                continue  # connexion vers un nœud inexistant (sécurité)
            dist = c["distance_km"]
            # Bi-directional insert
            conn.execute(
                "INSERT OR IGNORE INTO Location_Connections (source_id, target_id, distance_km) "
                "VALUES (?, ?, ?);", (src, tgt, dist))
            conn.execute(
                "INSERT OR IGNORE INTO Location_Connections (source_id, target_id, distance_km) "
                "VALUES (?, ?, ?);", (tgt, src, dist))
            added_conns += 1
        added_conns += _open_ways(conn)
        conn.commit()

    on_status(f"Map generation complete: {added_locs} locations, {added_conns} connections added.")
    _sync_source(db_path)
    return {"added_locs": added_locs, "added_conns": added_conns}


# Cibles nommées (Populate tab, PreviewPopulateTask, CLI).
POPULATE_TARGETS: dict[str, Callable[..., Any]] = {
    "meta": populate_meta,
    "stats": populate_stats,
    "entities": populate_entities,
    "rules": populate_rules,
    "events": populate_events,
    "lore": populate_lore,
    "map": populate_map,
}
