"""axiom/kernel/api.py

Version of the kernel API and the single catalogue of public extension points.

`KERNEL_API` is compared with the `axiom_api` field of every manifest: a mod written
for another API version is not loaded (D12, "versions Minecraft" logic).

`PUBLIC_HOOKS` / `PUBLIC_SLOTS` list the hooks and slots that are *really* fired or
read by the engine and the official mods (established by grepping
`invoke_hook|execute_hook|get_slot|get_slot_contributions|apply_slot_chain`).
This list is the only source used by the scaffold (`axiom mod new`), the LLM mod
creator prompt and the tester (which refuses an unknown `axiom.*` name).
Mods may still create their own hooks and slots in their own namespace (D10).

Note: the `axiom.step:*`, `axiom.turn:*` and `axiom.world:*` points belong to the
official mods; this catalogue should move to (or be generated from) those mods
once they export their own constants.

Patch convention (§6.2): a function of the engine becomes a stable patch target by
decorating it with `@patchable("<module>:<qualname>")` (see `axiom.kernel.patcher`).
Any other function or method can still be targeted by `module:func` or
`module:Class.method` through the bytecode fallback.
"""

from __future__ import annotations

import re

KERNEL_API: int = 1


# hook name -> what the callback receives / when it is fired
PUBLIC_HOOKS: dict[str, str] = {
    "axiom.kernel:execute_step": (
        "Runs a whole step (TurnStepContext). Only the last mod of the order is called (one "
        "pipeline plays the turn). Critical: exceptions propagate."
    ),
    "axiom.kernel:regenerate_step": (
        "Writes a new narrative variant of a played step (TurnStepContext, `result` = the text, "
        "a str). Only the last mod of the order is called. Critical: exceptions propagate."
    ),
    "axiom.kernel:collect_intents": (
        "Before a solo turn: add to `intents` the actions of the characters a mod plays "
        "(TurnStepContext; `hero_entity_id` for a companion). Values can be read, not written. "
        "An unreachable LLM stops the turn; any other error is a fault of the mod."
    ),
    "axiom.session:on_narrative_edited": (
        "The narration of a played turn changed outside a turn: message edited, variant "
        "switched or regenerated (axiom.edits.NarrativeEdit)."
    ),
    "axiom.session:on_state_edited": (
        "A save was corrected or story canonized outside a turn (axiom.edits.StateEdit)."
    ),
    "axiom.step:gather_context": "After context gathering, before the prompt is built (TurnContext).",
    "axiom.step:response_parsed": (
        "After the LLM answer is parsed and output fields routed, before arbitration (TurnContext)."
    ),
    "axiom.step:arbitrate_mutations": "While state mutations are arbitrated (TurnContext).",
    "axiom.step:after_step": "After rules and mutations are staged, before commit (TurnContext).",
    "axiom.turn:arbitrate_stats": "During stats arbitration (TurnContext).",
    "axiom.universe:compile": "Universe compilation (compile context).",
    "axiom.universe:decompile": "Universe decompilation (decompile context).",
    "axiom.universe:refresh_definition": "Universe definition refresh in dev mode.",
}

# slot name -> (rule, description)
PUBLIC_SLOTS: dict[str, tuple[str, str]] = {
    "axiom.kernel:locales": ("collect", "(lang_code, {key: text}) translation tables."),
    "axiom.kernel:data_folders": (
        "collect",
        "Folder (Path) of content without code: lore, stats, rules, prompts. The `data/` folder of a "
        "mod is contributed automatically.",
    ),
    "axiom.kernel:help_entries": ("collect", "In-app help entries."),
    "axiom.turn:prompt_sections": (
        "collect",
        "(id, position, depth, text, order) tuple — or (position, text), (position, depth, text), "
        "a plain string, or a dict {'position', 'text' | 'content' | 'builder', 'depth', 'order'} — "
        "or a callable(turn_ctx) returning one of these (None = nothing this turn). "
        "position: 'system', 'after_system', 'before_system', 'after_lore', 'pre_history', "
        "'post_history', 'user', 'in_chat' (system message `depth` messages before the end), "
        "'rag' or 'context' (one [MEMORY] line per text line). "
        "'check': True on a dict that says the state of the game: also shown to the AI that reads the story again "
        "to correct its data block. "
        "A malformed section disables its mod with the reason.",
    ),
    "axiom.turn:output_fields": (
        "collect",
        "{'name', 'schema', 'instruction', 'handler': fn(value, turn_ctx)} (recommended), "
        "(field_name, handler(value, turn_ctx)), or {field_name: handler}: routes a parsed LLM output field. "
        "'schema' is an EXAMPLE of the value the narrator fills in, e.g. [{'npc': '...', 'delta': 0}]. "
        "'check': True lets the second reading of the story correct this field (online AIs); {'only_adds': True, 'ask': "
        "(key, question)}: it may only add entries (put last: the handler sorts out two that say the same), after answering the question.",
    ),
    "axiom.turn:stream_filter": ("chain", "callable(token) -> token, applied while streaming."),
    "axiom.turn:final_text_filter": (
        "chain",
        "callable(text) or callable(text, turn_ctx) -> text, applied to the final narration, after the handlers of "
        "`output_fields`. Also applied to another version of an old turn (`turn_ctx.is_regeneration`): then write "
        "nothing, and read what the turn had recorded.",
    ),
    "axiom.turn:recorded_changes": (
        "collect",
        "{'events': [event types], 'part': section of the save, 'describe': fn(conn, save_id, event_type, payload) -> dict, "
        "'set_counted': fn(conn, save_id, event_type, payload, counted)}: shows under the story what this mod "
        "recorded, and lets the player undo it (`axiom.turn_changes`).",
    ),
    "axiom.turn:llm_backend": ("exclusive", "LLM backend instance or factory."),
    "axiom.options:entries": (
        "collect",
        "{'name', 'title', 'normal': True | False | number | one of 'choices', 'choices': [...], 'min', 'max', 'loses': what "
        "the player loses without it, 'saves': ['prompt' | 'requests' | 'memory'], 'light', 'balanced', 'full', 'local': value in "
        "that profile (local = a local AI in automatic mode)}: an option of this mod in the table of options. Read it with "
        "`axiom.options.option_value('mod.id:name', normal)`.",
    ),
    "axiom.providers:drivers": ("collect", "LLM provider drivers."),
    "axiom.world:custom_rules": ("collect", "Extra arbitration rules."),
    "axiom.world:character_notes": (
        "collect",
        "fn(db_path, save_id, player_id) -> {entity_id: {'title', 'text', 'detail': why, 'tone': 'good' | 'bad' | ''}}: a line "
        "on the card of a character, in every interface. Plain text.",
    ),
    "axiom.ui.qt:sidebar_widget": (
        "collect",
        "A PySide6 QWidget CLASS, a (title, class) pair or {'title', 'widget': class | 'factory': fn(config)} (desktop "
        "app only). Never a widget already built in `init`: without the desktop app, Qt stops the whole process.",
    ),
    "axiom.ui.qt:settings_tab": ("collect", "Same as `axiom.ui.qt:sidebar_widget`, in the settings window."),
    "axiom.ui.web:side_panel": (
        "collect",
        "{'id', 'title', 'render': fn(session) -> str, 'order'}: a panel of the web page. PLAIN TEXT "
        "(emoji and line breaks allowed), never HTML. `title` may be a function without argument, called each time it is "
        "shown, for a translated text. Read this mod's data with `ctx.store.get(session, key, default)`.",
    ),
    "axiom.ui.web:settings_tab": (
        "collect",
        "{'id', 'title', 'fields': [{'key', 'label', 'type': 'text' | 'number' | 'bool', 'default'}]}: "
        "the values are read in `ctx.config`.",
    ),
    "axiom.ui.web:action_button": (
        "collect",
        "{'id', 'label', 'on_click': fn(session) -> str | None (message shown), 'order'}: a button of the web page. "
        "`label` may be a function without argument, as the title of a panel. "
        "To write data there: `ctx.store.set(session, key, value)`.",
    ),
    "axiom.help_system:contributions": ("collect", "In-app help system contributions."),
}

# Namespaces reserved to the public catalogue: a name there must be listed above
# (or declared by the mod itself in [provides_slots]).
_RESERVED_NAMESPACES = ("axiom.",)

_NAME_REGEX = re.compile(r"^[a-zA-Z0-9_.-]+:[a-zA-Z0-9_.-]+$")


def check_extension_point(name: str, kind: str, own_slots: set[str] | frozenset[str] = frozenset()) -> str | None:
    """Return an error message if `name` is not a usable hook/slot name, else None.

    kind: "hook" or "slot". Names in a reserved namespace must exist in the public
    catalogue (or be declared by the mod itself); other namespaces are free (D10).
    """
    if not _NAME_REGEX.match(name or ""):
        return f"Invalid {kind} name '{name}'. Expected 'namespace:name'."
    if name in own_slots:
        return None
    known = PUBLIC_HOOKS if kind == "hook" else PUBLIC_SLOTS
    if name.startswith(_RESERVED_NAMESPACES) and name not in known:
        return (
            f"Unknown {kind} '{name}': it is never fired by Axiom. "
            f"Known {kind}s: {', '.join(sorted(known))}."
        )
    return None


# ---------------------------------------------------------------------------
# Version specifiers for mod dependencies
# ---------------------------------------------------------------------------

_SIMPLE_SPEC = re.compile(r"^(>=|<=|==|!=|~=|>|<|=)?\s*(\d+(?:\.\d+)*)$")


def _vtuple(v: str) -> tuple[int, ...]:
    core = re.split(r"[-+]", v.strip(), maxsplit=1)[0]
    return tuple(int(p) for p in core.split("."))


def _split_semver_pre(v: str) -> tuple[tuple[int, ...], int, str]:
    """Return (numeric_core, release_flag, prerelease_str) where release_flag=1 > prerelease=0."""
    no_build = v.strip().split("+", 1)[0]
    if "-" in no_build:
        core_str, pre = no_build.split("-", 1)
        return _vtuple(core_str), 0, pre
    return _vtuple(no_build), 1, ""


def _simple_match(version: str, op: str, target: str) -> bool:
    try:
        a_core, a_rel, a_pre = _split_semver_pre(version)
        b_core, b_rel, b_pre = _split_semver_pre(target)
    except ValueError:
        return False
    n = max(len(a_core), len(b_core))
    a_pad = a_core + (0,) * (n - len(a_core))
    b_pad = b_core + (0,) * (n - len(b_core))
    a = (a_pad, a_rel, a_pre)
    b = (b_pad, b_rel, b_pre)
    if op in ("==", "="):
        return a == b
    if op == "!=":
        return a != b
    if op == ">=":
        return a >= b
    if op == "<=":
        return a <= b
    if op == ">":
        return a > b
    if op == "<":
        return a < b
    if op == "~=":
        if len(b_core) < 2:
            return False
        prefix = b_core[:-1]
        return a >= b and a_pad[: len(prefix)] == prefix
    return False


def validate_version_spec(spec: str) -> None:
    """Raise ValueError if `spec` is not a valid version specifier ('*' = any)."""
    spec = (spec or "").strip()
    if spec in ("", "*"):
        return
    try:
        from packaging.specifiers import SpecifierSet
        SpecifierSet(spec)
        return
    except ImportError:
        pass
    except Exception as err:
        raise ValueError(f"Invalid version specifier '{spec}': {err}") from err
    for part in spec.split(","):
        m = _SIMPLE_SPEC.match(part.strip())
        if not m:
            raise ValueError(f"Invalid version specifier '{spec}'.")
        if m.group(1) == "~=" and len(_vtuple(m.group(2))) < 2:
            raise ValueError(f"Invalid version specifier '{spec}': ~= requires at least two version segments.")


def version_satisfies(version: str, spec: str) -> bool:
    """Check `version` against a specifier such as '>=1.0.0,<2' ('*' = any)."""
    spec = (spec or "").strip()
    if spec in ("", "*"):
        return True
    try:
        from packaging.specifiers import SpecifierSet
        from packaging.version import Version
        return SpecifierSet(spec).contains(Version(version), prereleases=True)
    except (ImportError, Exception):
        pass
    for part in spec.split(","):
        m = _SIMPLE_SPEC.match(part.strip())
        if not m or not _simple_match(version, m.group(1) or "==", m.group(2)):
            return False
    return True
