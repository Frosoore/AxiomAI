"""axiom/kernel/manifest.py

Declarative manifest parser and strict validator for Axiom AI mods (.axmod).
Reads mod.toml from disk or ZIP archive without executing any Python code.
"""

from __future__ import annotations

import json
import re
import tomllib
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from axiom.logger import logger


class ManifestError(Exception):
    """Raised when a mod manifest is missing, malformed, or fails validation."""


_MOD_ID_REGEX = re.compile(r"^[a-zA-Z0-9_-]+(?:\.[a-zA-Z0-9_-]+)+$")
_SEMVER_REGEX = re.compile(r"^\d+\.\d+\.\d+(-[a-zA-Z0-9_.-]+)?(\+[a-zA-Z0-9_.-]+)?$")


@dataclass(frozen=True)
class ModDependency:
    """Represents a dependency declared by a mod."""

    name: str
    version_spec: str = "*"
    optional: bool = False


@dataclass(frozen=True)
class ModOrdering:
    """Sequencing and conflict constraints declared in [ordering]."""

    after: list[str] = field(default_factory=list)
    before: list[str] = field(default_factory=list)
    conflicts: list[str] = field(default_factory=list)
    provides: list[str] = field(default_factory=list)
    # Provided ids this mod stands in for when no other loaded mod provides them: it is
    # then loaded even if disabled by default (never against the user's explicit choice).
    fallback_for: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class ModContributes:
    """Declared extension point contributions in [contributes]."""

    hooks: list[str] = field(default_factory=list)
    slots: list[str] = field(default_factory=list)
    patches: list[str] = field(default_factory=list)
    # True when the mod runs "raw" code with side effects the kernel cannot undo
    # (monkeypatching, global state...): it can only be disabled at next launch (D-5).
    raw_code: bool = False


@dataclass(frozen=True)
class ModManifest:
    """Strictly validated in-memory representation of a mod.toml manifest."""

    id: str
    version: str
    axiom_api: int
    name: str = ""
    description: str = ""
    author: str = ""
    dependencies: dict[str, ModDependency] = field(default_factory=dict)
    ordering: ModOrdering = field(default_factory=ModOrdering)
    contributes: ModContributes = field(default_factory=ModContributes)
    provides_slots: dict[str, str] = field(default_factory=dict)
    storage: dict[str, Any] = field(default_factory=dict)
    # `[schema]`: version of the mod's save data, and the function that upgrades it.
    schema_version: int = 0
    schema_migrate: str | None = None
    python_requires: list[str] = field(default_factory=list)
    raw_data: dict[str, Any] = field(default_factory=dict)
    locales: dict[str, dict[str, Any]] = field(default_factory=dict)

    def localized_name(self, lang: str | None = None) -> str:
        """Return the localized name/title of this mod for the specified language.

        If no language is specified, the application's active language is used.
        Fallback chain:
        1. Requested language (from locales/<lang>.json or locales/<lang>.toml)
        2. English ('en')
        3. Any first available translation defined in the mod
        4. Manifest default name (from mod.toml)
        """
        if lang is None:
            try:
                from axiom.kernel.settings import current_language
                lang = current_language()
            except Exception:
                lang = "en"

        # 1. Requested language
        if lang in self.locales:
            val = self.locales[lang].get("title") or self.locales[lang].get("name")
            if val:
                return str(val)

        # 2. English fallback
        if "en" in self.locales:
            val = self.locales["en"].get("title") or self.locales["en"].get("name")
            if val:
                return str(val)

        # 3. Any available translation (e.g. community mod providing only one language)
        for loc_dict in self.locales.values():
            val = loc_dict.get("title") or loc_dict.get("name")
            if val:
                return str(val)

        # 4. Manifest default
        return self.name or self.id

    def localized_description(self, lang: str | None = None) -> str:
        """Return the localized description of this mod for the specified language.

        If no language is specified, the application's active language is used.
        Fallback chain:
        1. Requested language (from locales/<lang>.json or locales/<lang>.toml)
        2. English ('en')
        3. Any first available translation defined in the mod
        4. Manifest default description (from mod.toml)
        """
        if lang is None:
            try:
                from axiom.kernel.settings import current_language
                lang = current_language()
            except Exception:
                lang = "en"

        # 1. Requested language
        if lang in self.locales:
            val = self.locales[lang].get("description")
            if val:
                return str(val)

        # 2. English fallback
        if "en" in self.locales:
            val = self.locales["en"].get("description")
            if val:
                return str(val)

        # 3. Any available translation (e.g. community mod providing only one language)
        for loc_dict in self.locales.values():
            val = loc_dict.get("description")
            if val:
                return str(val)

        # 4. Manifest default
        return self.description


_HANDLER_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*(\.[A-Za-z_][A-Za-z0-9_]*)*:[A-Za-z_][A-Za-z0-9_]*$")
_SQL_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")

#: Storage policies a mod can declare (DOC §10.2). "derived" is reserved to the kernel.
STORAGE_POLICIES = ("events", "versioned_kv", "step_keyed_table", "custom")


def _parse_storage_section(section: Any) -> dict[str, dict[str, Any]]:
    """Validate `[storage]` and return {name: normalized declaration}.

    - ``events``: the data is typed events in the kernel journal (``Event_Log``), read
      through reducers (``ctx.journal``);
    - ``versioned_kv``: the data is in the kernel ``Mod_KV`` table (``ctx.store``);
    - ``step_keyed_table``: a SQL table of the mod, rewound/forked by its step column.
      Keys: ``table`` (default: the entry name), ``step_column`` (default ``turn_id``),
      ``columns`` (required: copied by the fork), ``id_column``, ``id_autoincrement``;
    - ``custom``: the mod's own rewind/fork code. Either declared here as
      ``rewind`` / ``fork`` / ``snapshot`` = ``"module:function"`` of the mod (e.g.
      ``"storage:rewind_facts"``) — then the kernel runs them even while the mod is
      disabled (only that module is loaded) —, or registered by ``init()`` through
      ``ctx.register_storage`` / ``ctx.register_table_storage`` (active mod only).
      ``table`` names its SQL table; without one the store is outside the database
      (vector memory, files) and runs after the SQL commit.
    A SQL table may set ``create = "module:function"``: ``function(conn)`` creates or
    upgrades it. The kernel runs it on every database it creates, opens, rewinds or
    forks, mod enabled or not: it must be idempotent and must not commit.
    A ``step_keyed_table`` may set ``fork_with = "<table>"``: copied at fork time by
    that table's handler (ids shared inside JSON), rewound generically.

    A ``custom`` entry can also expose its data to the save editor as a named
    ``section`` (e.g. ``"inventory"``): ``state(conn, save_id, turn_id, present) ->
    (rows, historical)``, ``load(conn, save_id, rows, turn_id, replace)`` and
    ``diff(before_rows, after_rows) -> rows`` — run by the kernel's save tools
    (materialize, TOML export/import, corrections), mod enabled or not.
    """
    if section in (None, {}):
        return {}
    if not isinstance(section, dict):
        raise ManifestError("[storage] must be a table of {name = { policy = ... }}.")
    storage: dict[str, dict[str, Any]] = {}
    for name, spec in section.items():
        if not isinstance(spec, dict):
            raise ManifestError(f"[storage] '{name}': expected {{ policy = \"...\" }}, got {spec!r}.")
        policy = spec.get("policy")
        if policy not in STORAGE_POLICIES:
            raise ManifestError(
                f"[storage] '{name}': unknown policy {policy!r} "
                f"(expected one of {', '.join(STORAGE_POLICIES)})."
            )
        entry: dict[str, Any] = {"policy": policy}
        if policy == "step_keyed_table":
            table_name = str(spec.get("table", name))
            if not _SQL_IDENT_RE.match(table_name):
                raise ManifestError(f"[storage] '{name}': invalid SQL table identifier {table_name!r}.")
            columns = spec.get("columns")
            if not isinstance(columns, list) or not columns or not all(isinstance(c, str) for c in columns):
                raise ManifestError(f"[storage] '{name}': step_keyed_table needs `columns` (list of column names).")
            for col in columns:
                if not _SQL_IDENT_RE.match(col):
                    raise ManifestError(f"[storage] '{name}': invalid SQL column identifier {col!r}.")
            step_column = spec.get("step_column", "turn_id")
            if not isinstance(step_column, str) or step_column not in columns:
                raise ManifestError(f"[storage] '{name}': `step_column` {step_column!r} must be one of `columns`.")
            id_column = spec.get("id_column")
            if id_column is not None and id_column not in columns:
                raise ManifestError(f"[storage] '{name}': `id_column` {id_column!r} must be one of `columns`.")
            if "save_id" not in columns:
                raise ManifestError(f"[storage] '{name}': a save table needs a `save_id` column.")
            entry.update(
                table=table_name,
                step_column=step_column,
                columns=list(columns),
                id_column=id_column,
                id_autoincrement=bool(spec.get("id_autoincrement", False)),
                fork_with=str(spec["fork_with"]) if spec.get("fork_with") else None,
            )
        elif policy == "custom":
            if "table" in spec:
                table_name = str(spec["table"])
                if not _SQL_IDENT_RE.match(table_name):
                    raise ManifestError(f"[storage] '{name}': invalid SQL table identifier {table_name!r}.")
                entry["table"] = table_name
            for hook in ("rewind", "fork", "snapshot", "state", "load", "diff"):
                ref = spec.get(hook)
                if ref is None:
                    continue
                if not isinstance(ref, str) or not _HANDLER_RE.match(ref):
                    raise ManifestError(
                        f"[storage] '{name}': `{hook}` must be \"module:function\" of the mod, got {ref!r}."
                    )
                entry[hook] = ref
            if "snapshot" in entry and "table" not in entry:
                raise ManifestError(f"[storage] '{name}': `snapshot` needs a SQL `table`.")
            if "section" in spec:
                if not isinstance(spec["section"], str) or not spec["section"].isidentifier():
                    raise ManifestError(f"[storage] '{name}': `section` must be a simple name.")
                entry["section"] = spec["section"]
        if "create" in spec:
            ref = spec["create"]
            if not isinstance(ref, str) or not _HANDLER_RE.match(ref):
                raise ManifestError(
                    f"[storage] '{name}': `create` must be \"module:function\" of the mod, got {ref!r}."
                )
            if "table" not in entry:
                raise ManifestError(f"[storage] '{name}': `create` needs a SQL `table`.")
            entry["create"] = ref
        if "time_provider" in spec:
            ref = spec["time_provider"]
            if not isinstance(ref, str) or not _HANDLER_RE.match(ref):
                raise ManifestError(
                    f"[storage] '{name}': `time_provider` must be \"module:function\" of the mod, got {ref!r}."
                )
            entry["time_provider"] = ref
        allowed = {"policy", "table", "step_column", "columns", "id_column", "id_autoincrement",
                   "fork_with", "rewind", "fork", "snapshot", "section", "state", "load", "diff",
                   "time_provider", "create"}
        unknown = set(spec) - allowed
        if unknown:
            raise ManifestError(f"[storage] '{name}': unknown key(s) {', '.join(sorted(unknown))}.")
        storage[str(name)] = entry
    return storage


def _parse_schema_section(section: Any) -> tuple[int, str | None]:
    """Validate `[schema]`: ``version`` (int >= 1) and optionally ``migrate = "module:function"``.

    ``function(conn, from_version)`` brings the mod's data from ``from_version`` to the next
    version (a save that never had the mod starts at 0). Without ``migrate``, ``init()``
    declares the steps itself with ``ctx.register_migrations``."""
    if section in (None, {}):
        return 0, None
    if not isinstance(section, dict):
        raise ManifestError(f"Invalid [schema]: expected a table, got {type(section).__name__}.")
    unknown = set(section) - {"version", "migrate"}
    if unknown:
        raise ManifestError(f"Invalid [schema]: unknown key(s) {', '.join(sorted(unknown))}.")
    version = section.get("version")
    if not isinstance(version, int) or isinstance(version, bool) or version < 1:
        raise ManifestError(f"Invalid [schema] 'version': expected an integer >= 1, got {version!r}.")
    migrate = section.get("migrate")
    if migrate is not None and (not isinstance(migrate, str) or not _HANDLER_RE.match(migrate)):
        raise ManifestError(f"Invalid [schema] 'migrate': expected \"module:function\" of the mod, got {migrate!r}.")
    return version, migrate


def parse_manifest_string(toml_str: str, locales: dict[str, dict[str, Any]] | None = None) -> ModManifest:
    """Parse and strictly validate a TOML string as a ModManifest."""
    try:
        data = tomllib.loads(toml_str)
    except Exception as err:
        raise ManifestError(f"Failed to parse TOML manifest: {err}") from err

    mod_section = data.get("mod")
    if not isinstance(mod_section, dict):
        raise ManifestError("Manifest missing required [mod] table.")

    mod_id = mod_section.get("id")
    if not isinstance(mod_id, str) or not _MOD_ID_REGEX.match(mod_id):
        raise ManifestError(
            f"Invalid mod id '{mod_id}'. Mod ID must be namespaced like 'author.name' (matching {_MOD_ID_REGEX.pattern})."
        )

    version = mod_section.get("version")
    if not isinstance(version, str) or not _SEMVER_REGEX.match(version):
        raise ManifestError(
            f"Invalid mod version '{version}'. Expected valid SemVer (e.g. '1.0.0')."
        )

    api_raw = mod_section.get("axiom_api")
    if isinstance(api_raw, bool) or not isinstance(api_raw, (int, str)):
        raise ManifestError(
            f"Invalid axiom_api '{api_raw}'. Must be an integer >= 1."
        )
    try:
        axiom_api = int(api_raw)
        if axiom_api < 1 or (isinstance(api_raw, str) and not api_raw.strip().isdigit()):
            raise ValueError()
    except (TypeError, ValueError) as err:
        raise ManifestError(
            f"Invalid axiom_api '{api_raw}'. Must be an integer >= 1."
        ) from err

    name = str(mod_section.get("name", mod_id))
    description = str(mod_section.get("description", ""))
    author = str(mod_section.get("author", ""))

    # Dependencies
    deps: dict[str, ModDependency] = {}
    deps_section = data.get("dependencies", {})
    if not isinstance(deps_section, dict):
        raise ManifestError(f"Invalid [dependencies]: expected a table, got {type(deps_section).__name__}.")
    if isinstance(deps_section, dict):
        for dep_name, dep_spec in deps_section.items():
            if isinstance(dep_spec, str):
                deps[dep_name] = ModDependency(name=dep_name, version_spec=dep_spec, optional=False)
            elif isinstance(dep_spec, dict):
                v_spec = str(dep_spec.get("version", "*"))
                opt = bool(dep_spec.get("optional", False))
                deps[dep_name] = ModDependency(name=dep_name, version_spec=v_spec, optional=opt)
            else:
                raise ManifestError(
                    f"Invalid dependency '{dep_name}': expected a version string or a table."
                )
        from axiom.kernel.api import validate_version_spec
        for dep in deps.values():
            try:
                validate_version_spec(dep.version_spec)
            except ValueError as err:
                raise ManifestError(f"Dependency '{dep.name}': {err}") from err

    def _str_list(section: Any, key: str, section_label: str) -> list[str]:
        if not isinstance(section, dict) or key not in section or section[key] is None:
            return []
        val = section[key]
        if not isinstance(val, list) or not all(isinstance(x, str) for x in val):
            raise ManifestError(
                f"Invalid [{section_label}].{key}: expected a list of strings, got {type(val).__name__}."
            )
        return list(val)

    # Ordering
    ordering_section = data.get("ordering", {})
    if not isinstance(ordering_section, dict):
        raise ManifestError(f"Invalid [ordering]: expected a table, got {type(ordering_section).__name__}.")
    after_list = _str_list(ordering_section, "after", "ordering")
    before_list = _str_list(ordering_section, "before", "ordering")
    conflicts_list = _str_list(ordering_section, "conflicts", "ordering")
    provides_list = _str_list(ordering_section, "provides", "ordering")
    fallback_list = _str_list(ordering_section, "fallback_for", "ordering")
    not_provided = [role for role in fallback_list if role not in provides_list]
    if not_provided:
        raise ManifestError(
            f"Invalid [ordering] 'fallback_for': {', '.join(not_provided)} must also be listed in 'provides'."
        )
    ordering = ModOrdering(
        after=after_list,
        before=before_list,
        conflicts=conflicts_list,
        provides=provides_list,
        fallback_for=fallback_list,
    )

    # Contributes
    contrib_section = data.get("contributes", {})
    if not isinstance(contrib_section, dict):
        raise ManifestError(f"Invalid [contributes]: expected a table, got {type(contrib_section).__name__}.")
    hooks = _str_list(contrib_section, "hooks", "contributes")
    slots = _str_list(contrib_section, "slots", "contributes")
    patches = _str_list(contrib_section, "patches", "contributes")
    raw_code = bool(contrib_section.get("raw_code", False)) if isinstance(contrib_section, dict) else False
    contributes = ModContributes(hooks=hooks, slots=slots, patches=patches, raw_code=raw_code)

    # Storage (DOC §10.2): one declared policy per save data
    storage = _parse_storage_section(data.get("storage", {}))

    schema_version, schema_migrate = _parse_schema_section(data.get("schema"))

    # Provides slots (slot declarations)
    _VALID_SLOT_RULES = {"exclusive", "chain", "collect"}
    provides_slots_section = data.get("provides_slots", {})
    if not isinstance(provides_slots_section, dict):
        raise ManifestError(
            f"Invalid [provides_slots]: expected a table, got {type(provides_slots_section).__name__}."
        )
    provides_slots: dict[str, str] = {}
    if isinstance(provides_slots_section, dict):
        for slot_name, slot_spec in provides_slots_section.items():
            if isinstance(slot_spec, dict):
                rule_val = str(slot_spec.get("rule", "collect")).lower()
            elif isinstance(slot_spec, str):
                rule_val = slot_spec.lower()
            else:
                raise ManifestError(
                    f"Invalid [provides_slots] '{slot_name}': expected string or table."
                )
            if rule_val not in _VALID_SLOT_RULES:
                raise ManifestError(
                    f"Invalid [provides_slots] '{slot_name}' rule '{rule_val}': "
                    f"expected one of {', '.join(sorted(_VALID_SLOT_RULES))}."
                )
            provides_slots[slot_name] = rule_val

    # Python dependencies (Decision D-7)
    python_section = data.get("python", {})
    if not isinstance(python_section, dict):
        raise ManifestError(f"Invalid [python]: expected a table, got {type(python_section).__name__}.")
    if isinstance(python_section, dict) and "requires" in python_section:
        py_reqs = _str_list(python_section, "requires", "python")
    elif "python_requires" in data:
        py_reqs = _str_list(data, "python_requires", "root")
    else:
        py_reqs = []

    return ModManifest(
        id=mod_id,
        version=version,
        axiom_api=axiom_api,
        name=name,
        description=description,
        author=author,
        dependencies=deps,
        ordering=ordering,
        contributes=contributes,
        provides_slots=provides_slots,
        storage=storage,
        schema_version=schema_version,
        schema_migrate=schema_migrate,
        python_requires=py_reqs,
        raw_data=data,
        locales=locales or {},
    )



def parse_manifest_file(file_path: str | Path) -> ModManifest:
    """Read a mod.toml file from disk and return its parsed ModManifest.

    Automatically reads any translation files located in the adjacent `locales/` directory.
    """
    p = Path(file_path)
    if not p.is_file():
        raise ManifestError(f"Manifest file not found: {p}")
    try:
        content = p.read_text(encoding="utf-8-sig")  # the Notepad of Windows may add a mark
    except Exception as err:
        raise ManifestError(f"Failed to read manifest file {p}: {err}") from err

    locales: dict[str, dict[str, Any]] = {}
    locales_dir = p.parent / "locales"
    if locales_dir.is_dir():
        for loc_file in sorted(locales_dir.iterdir()):
            if not loc_file.is_file():
                continue
            lang_code = loc_file.stem.lower()
            try:
                raw_text = loc_file.read_text(encoding="utf-8-sig")
                if loc_file.suffix.lower() == ".json":
                    d = json.loads(raw_text)
                elif loc_file.suffix.lower() == ".toml":
                    d = tomllib.loads(raw_text)
                else:
                    continue
                if isinstance(d, dict):
                    locales[lang_code] = d
            except Exception as err:
                logger.debug("Failed to read locale file %s: %s", loc_file, err)

    return parse_manifest_string(content, locales=locales)


def load_manifest_from_archive(archive_path: str | Path) -> ModManifest:
    """Extract mod.toml from an .axmod ZIP archive into memory and parse it.

    Automatically extracts any translation files located in the archive's `locales/` directory.
    """
    p = Path(archive_path)
    if not p.is_file():
        raise ManifestError(f"Mod archive not found: {p}")
    try:
        with zipfile.ZipFile(p, mode="r") as zf:
            manifest_candidates: list[tuple[int, str, str]] = []
            locale_names: list[str] = []
            for name in zf.namelist():
                norm = name.replace("\\", "/")
                norm_lower = norm.lower()
                if norm_lower == "mod.toml" or norm_lower.endswith("/mod.toml"):
                    depth = norm_lower.count("/")
                    manifest_candidates.append((depth, len(norm), name))
                elif "/locales/" in norm_lower or norm_lower.startswith("locales/"):
                    if norm_lower.endswith(".json") or norm_lower.endswith(".toml"):
                        locale_names.append(name)

            if not manifest_candidates:
                raise ManifestError(f"Archive '{p.name}' does not contain 'mod.toml'.")
            # Pick the shallowest mod.toml so nested fixtures (e.g. tests/fixtures/mod.toml)
            # never hijack the root manifest.
            manifest_candidates.sort(key=lambda item: (item[0], item[1], item[2]))
            target_name = manifest_candidates[0][2]
            top_prefix = target_name.replace("\\", "/")[:-len("mod.toml")]
            if top_prefix:
                top_prefix_lower = top_prefix.lower()
                locale_names = [
                    n for n in locale_names
                    if n.replace("\\", "/").lower().startswith(top_prefix_lower + "locales/")
                ]
            else:
                locale_names = [
                    n for n in locale_names
                    if n.replace("\\", "/").lower().startswith("locales/")
                ]
            content = zf.read(target_name).decode("utf-8-sig")

            locales: dict[str, dict[str, Any]] = {}
            for loc_entry in locale_names:
                stem = Path(loc_entry).stem.lower()
                try:
                    raw_text = zf.read(loc_entry).decode("utf-8-sig")
                    if loc_entry.lower().endswith(".json"):
                        d = json.loads(raw_text)
                    elif loc_entry.lower().endswith(".toml"):
                        d = tomllib.loads(raw_text)
                    else:
                        continue
                    if isinstance(d, dict):
                        locales[stem] = d
                except Exception as err:
                    logger.debug("Failed to read locale entry %s in %s: %s", loc_entry, p, err)

            return parse_manifest_string(content, locales=locales)
    except zipfile.BadZipFile as err:
        raise ManifestError(f"Archive '{p.name}' is not a valid ZIP/.axmod archive: {err}") from err


def load_manifest(path: str | Path) -> ModManifest:
    """Polymorphic loader for a manifest from a directory, .toml file, or .axmod archive."""
    p = Path(path)
    if p.is_dir():
        mod_toml = p / "mod.toml"
        if not mod_toml.is_file():
            raise ManifestError(f"Directory '{p}' does not contain 'mod.toml'.")
        return parse_manifest_file(mod_toml)
    elif p.is_file():
        if p.suffix.lower() == ".toml":
            return parse_manifest_file(p)
        else:
            return load_manifest_from_archive(p)
    raise ManifestError(f"Path does not exist: {p}")
