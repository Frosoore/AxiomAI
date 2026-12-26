"""axiom.options - the options of the mods in one table, and profiles that set them together.

The choices are kept in the settings of this mod: ``profile`` (a name), ``values`` (what the
player changed since) and ``profiles`` (those the player saved). A profile gives a value to the
options of mods installed later too.
"""

from __future__ import annotations

from typing import Any

from axiom.config import AppConfig, load_config, save_config, uses_online_ai
from axiom.kernel.context import ModContext
from axiom.kernel.registry import SlotRule
from axiom.logger import logger
from axiom.options import SERVICE, SLOT

MOD_ID = "axiom.options"
#: "auto" follows the AI: short instructions for a local one, which reads little at once.
PROFILES = ("auto", "light", "balanced", "full")


class OptionsService:
    """The options of the active mods and what the player chose (service ``options``)."""

    def __init__(self, ctx: ModContext) -> None:
        self._ctx = ctx

    # -- reading ---------------------------------------------------------

    def entries(self) -> dict[str, dict[str, Any]]:
        """{"mod.id:name": entry} in the order of the mods; a malformed entry stops its mod."""
        found = {}
        for mod_id, entry in self._ctx.get_slot_entries(SLOT):
            try:
                check_entry(entry)
            except ValueError as err:
                self._ctx.report_fault(mod_id, f"slot '{SLOT}'", err)
                continue
            found[f"{mod_id}:{entry['name']}"] = entry
        return found

    @staticmethod
    def _chosen(config: AppConfig) -> dict[str, Any]:
        chosen = config.mod_settings.get(MOD_ID)
        if not isinstance(chosen, dict):
            return {}
        # The file can be written by hand: what is no table there is ignored.
        chosen = {k: v for k, v in chosen.items() if k not in ("values", "profiles") or isinstance(v, dict)}
        if "profiles" in chosen:
            chosen["profiles"] = {k: v for k, v in chosen["profiles"].items() if isinstance(v, dict)}
        return chosen

    def profile(self, config: AppConfig | None = None) -> str:
        """Name of the profile in use."""
        chosen = self._chosen(config or load_config())
        name = str(chosen.get("profile") or "auto")
        return name if name in PROFILES or name in (chosen.get("profiles") or {}) else "auto"

    def value(self, option_id: str, normal: Any = None) -> Any:
        entry = self.entries().get(option_id)
        return normal if entry is None else self._value(option_id, entry, load_config())

    def _value(self, option_id: str, entry: dict[str, Any], config: AppConfig, values: bool = True) -> Any:
        chosen = self._chosen(config)
        profile = self.profile(config)
        mine = (chosen.get("profiles") or {}).get(profile) or {}
        if profile not in PROFILES:
            profile = str(mine.get("base") or "auto")
        local = profile == "auto" and not uses_online_ai(config)
        for source, key in (
            ((chosen.get("values") or {}) if values else {}, option_id), (mine.get("values") or {}, option_id),
            (entry, "local" if local else profile),
        ):
            if isinstance(source, dict) and key in source and _fits(entry, source[key]):
                return source[key]
        return entry["normal"]

    def table(self, config: AppConfig | None = None) -> dict[str, Any]:
        """All an interface needs: ``{"profile", "profiles": [names], "own_profiles": [names],
        "changed": bool, "options": [{"id", "mod_id", "mod_name", "type", "choices", "title",
        "loses", "saves", "value", "profile_value"}]}``. ``title`` and ``loses`` are ready to
        show when the mod wrote them in the player's language; ``title_key`` / ``loses_key``
        are translation keys (`tr(key, default=title)`)."""
        from axiom.kernel.loader import get_mod_status

        config = config or load_config()
        chosen = self._chosen(config)
        options = []
        for option_id, entry in self.entries().items():
            mod_id = option_id.partition(":")[0]
            status = get_mod_status(mod_id)
            key = "option_" + option_id.replace(".", "_").replace(":", "_")
            options.append({
                "id": option_id, "mod_id": mod_id,
                "mod_name": status.manifest.name if status and status.manifest else mod_id,
                "type": _type(entry), "choices": list(entry.get("choices") or []),
                "title": entry["title"], "loses": entry.get("loses", ""), "saves": list(entry.get("saves") or []),
                "title_key": key, "loses_key": f"{key}_loses",
                "value": self._value(option_id, entry, config),
                "profile_value": self._value(option_id, entry, config, values=False),
            })
        own = sorted(chosen.get("profiles") or {})
        return {
            "profile": self.profile(config), "profiles": list(PROFILES), "own_profiles": own,
            "changed": any(o["value"] != o["profile_value"] for o in options), "options": options,
        }

    # -- choosing --------------------------------------------------------
    # Each takes the settings being edited, or reads and saves them at once.

    def set_value(self, option_id: str, value: Any, config: AppConfig | None = None) -> None:
        entry = self.entries().get(option_id)
        if entry is None or not _fits(entry, value):
            raise ValueError(f"{option_id!r} cannot be {value!r}.")

        def change(chosen: dict[str, Any], cfg: AppConfig) -> None:
            values = chosen.setdefault("values", {})
            values.pop(option_id, None)
            if self._value(option_id, entry, cfg) != value:
                values[option_id] = value

        self._change(change, config)

    def set_profile(self, name: str, config: AppConfig | None = None) -> None:
        """Take a profile as it is: what the player had changed is forgotten."""
        def change(chosen: dict[str, Any], _cfg: AppConfig) -> None:
            if name not in PROFILES and name not in (chosen.get("profiles") or {}):
                raise ValueError(f"No profile is called {name!r}.")
            chosen.update(profile=name, values={})

        self._change(change, config)

    def save_profile(self, name: str, config: AppConfig | None = None) -> None:
        """Keep the options as they are now under a name of the player's."""
        name = name.strip()[:40]
        if not name or name in PROFILES:
            raise ValueError("This name cannot be used.")

        def change(chosen: dict[str, Any], cfg: AppConfig) -> None:
            base = self.profile(cfg)
            if base not in PROFILES:
                base = str(chosen["profiles"][base].get("base") or "auto")
            values = {i: self._value(i, e, cfg) for i, e in self.entries().items()}
            chosen.setdefault("profiles", {})[name] = {"base": base, "values": values}
            chosen.update(profile=name, values={})

        self._change(change, config)

    def delete_profile(self, name: str, config: AppConfig | None = None) -> None:
        def change(chosen: dict[str, Any], _cfg: AppConfig) -> None:
            (chosen.get("profiles") or {}).pop(name, None)
            if chosen.get("profile") == name:
                chosen.update(profile="auto", values={})

        self._change(change, config)

    @staticmethod
    def _change(change: Any, config: AppConfig | None) -> None:
        cfg = config or load_config()
        change(cfg.mod_settings.setdefault(MOD_ID, {}), cfg)
        if config is None:
            save_config(cfg)


def _type(entry: dict[str, Any]) -> str:
    return "choice" if entry.get("choices") else "bool" if isinstance(entry["normal"], bool) else "number"


def _fits(entry: dict[str, Any], value: Any) -> bool:
    kind = _type(entry)
    if kind == "choice":
        return value in entry["choices"]
    if kind == "bool":
        return isinstance(value, bool)
    return isinstance(value, (int, float)) and not isinstance(value, bool) and (
        entry.get("min", value) <= value <= entry.get("max", value))


def check_entry(entry: Any) -> None:
    """Raise ValueError, saying what is wrong, on a malformed option."""
    if not isinstance(entry, dict) or not all(isinstance(entry.get(k), str) and entry[k] for k in ("name", "title")):
        raise ValueError("an option is a dict with at least 'name', 'title' and 'normal'")
    if not isinstance(entry.get("normal"), (bool, int, float, str)) or (isinstance(entry["normal"], str) and not entry.get("choices")):
        raise ValueError(f"option {entry['name']!r}: 'normal' is True or False, a number, or one of 'choices'")
    for key in ("normal", "light", "balanced", "full", "local"):
        if key in entry and not _fits(entry, entry[key]):
            raise ValueError(f"option {entry['name']!r}: {key!r} cannot be {entry[key]!r}")


def init(ctx: ModContext) -> None:
    ctx.declare_slot(SLOT, SlotRule.COLLECT)
    ctx.register_service(SERVICE, OptionsService(ctx))
    try:
        from mods.axiom.options.ui.options_tab import OptionsTab
        ctx.contribute_slot("axiom.ui.qt:settings_tab", OptionsTab)
    except Exception as exc:  # no desktop toolkit here
        logger.debug("[axiom.options] No settings tab: %s", exc)
