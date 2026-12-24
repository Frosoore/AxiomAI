"""mods/axiom.illustrations/main.py

Official mod: axiom.illustrations (AI Scene & Character Illustration Generator)
Provides:
1. Contextual scene image generation via local Stable Diffusion WebUI or ComfyUI.
2. Hook 'axiom.step:after_step' generating scene visuals asynchronously post-commit.
3. Custom storage policy 'assets' ensuring surgical rollback of generated PNG files during rewind.
4. Public service 'illustrations' exposing generate_turn_image and truncate_assets.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from axiom import config as axiom_config
from axiom.config import AppConfig
from axiom.kernel.context import ModContext
from axiom.logger import logger


class IllustrationsService:
    """Public service exposed by axiom.illustrations."""

    def __init__(self, data_root: Path | None = None) -> None:
        self.data_root = data_root
        # Data root of each save seen in a turn (a Session may inject its own
        # data_dir): rewind and fork then touch the right assets folder.
        self._save_roots: dict[str, Path] = {}
        #: Why the last image asked for failed ("" = it did not).
        self.last_error = ""

    def remember_root(self, save_id: str, root: Path | None) -> None:
        if save_id and root is not None:
            self._save_roots[save_id] = Path(root)

    def _root_for(self, save_id: str, data_root: Path | None = None) -> Path:
        # Explicit root, else the root seen in this save's turns, else the data root
        # in effect (a Session with its own data_dir scopes it during rewind/fork).
        from axiom import paths
        return Path(data_root or self._save_roots.get(save_id) or self.data_root or paths._data_root())

    def generate_turn_image(
        self,
        save_id: str,
        turn_id: int,
        narrative_text: str,
        location_desc: str = "",
        character_desc: str = "",
        game_state_tag: str = "",
        cfg: AppConfig | None = None,
        llm: Any = None,
        force: bool = False,
        filename: str | None = None,
    ) -> Path | None:
        from mods.axiom.illustrations.image_generator import ImageGenerator

        config = cfg or axiom_config.load_config()
        if not force and not getattr(config, "image_generation_enabled", False):
            return None

        try:
            import uuid
            from axiom.epoch import get_session_epoch_manager
            epochs = get_session_epoch_manager(save_id)
            started = epochs.current
            img_gen = ImageGenerator(config, llm=llm)
            self.last_error = ""
            visual_prompt = img_gen.generate_prompt(
                narrative_text=narrative_text,
                location_desc=location_desc,
                character_desc=character_desc,
                game_state_tag=game_state_tag,
            )
            assets_dir = self._root_for(save_id) / "assets" / save_id
            if filename:
                res = img_gen.generate_image(visual_prompt, assets_dir, filename)
                self.last_error = img_gen.last_error
                return Path(res) if res else None
            # A rewind while the image is drawn: the turn is not the same any more.
            res = img_gen.generate_image(visual_prompt, assets_dir, f"turn_{turn_id}.tmp_{uuid.uuid4().hex[:8]}.png")
            if not res:
                self.last_error = img_gen.last_error
                return None
            final = Path(res).with_name(f"turn_{turn_id}.png")
            with epochs.guarded_write(started) as valid:
                if not valid:
                    Path(res).unlink(missing_ok=True)
                    logger.info("[axiom.illustrations] Discarded an image after a rewind.")
                    return None
                Path(res).replace(final)
            return final
        except Exception as exc:
            logger.warning("[axiom.illustrations] Image generation failed: %s", exc)
            self.last_error = str(exc)
            return None

    def truncate_assets(self, save_id: str, last_kept_turn_id: int, data_root: Path | None = None) -> int:
        """Delete PNG assets with turn_id > last_kept_turn_id."""
        from axiom.savestore import truncate_assets_in
        assets_dir = self._root_for(save_id, data_root) / "assets" / save_id
        return truncate_assets_in(assets_dir, last_kept_turn_id)

    def fork_assets(self, src_save_id: str, dst_save_id: str, at_turn: int) -> int:
        """Copy the illustrations of turns <= at_turn to the forked save."""
        import re
        import shutil

        root = self._root_for(src_save_id)
        src = root / "assets" / src_save_id
        if not src.is_dir():
            return 0
        dst = root / "assets" / dst_save_id
        copied = 0
        for f in src.glob("turn_*.png"):
            m = re.fullmatch(r"turn_(\d+)\.png", f.name)
            if m and int(m.group(1)) <= at_turn:
                dst.mkdir(parents=True, exist_ok=True)
                shutil.copy2(f, dst / f.name)
                copied += 1
        self.remember_root(dst_save_id, root)
        return copied


_SERVICE: IllustrationsService | None = None


def get_illustrations_service() -> IllustrationsService:
    global _SERVICE
    try:
        from mods.axiom.illustrations import storage as _ill_storage
        if _ill_storage._SERVICE_HOLDER[0] is not None:
            _SERVICE = _ill_storage._SERVICE_HOLDER[0]
            return _SERVICE
        if _SERVICE is None:
            _SERVICE = IllustrationsService()
        _ill_storage._SERVICE_HOLDER[0] = _SERVICE
        return _SERVICE
    except Exception:
        if _SERVICE is None:
            _SERVICE = IllustrationsService()
        return _SERVICE


def build_illustrations_prompt_section(ctx: Any) -> dict[str, str] | None:
    """Slot contribution to axiom.turn:prompt_sections (optional visual framing note)."""
    return None


def on_after_step(ctx: Any, mod_ctx: ModContext | None = None) -> None:
    """Hook: axiom.step:after_step.
    Extracts visual descriptions and schedules image generation post-commit.
    """
    # Read at call time (not bound at import): the current settings apply.
    config = axiom_config.load_config()
    if not getattr(config, "image_generation_enabled", False):
        return

    save_id = getattr(ctx, "save_id", "")
    turn_id = getattr(ctx, "turn_id", 0)
    narrative = getattr(ctx, "narrative_text", "")
    if not save_id or not narrative:
        return

    svc = get_illustrations_service()
    svc.remember_root(save_id, getattr(ctx, "data_root", None))
    location_desc = getattr(ctx, "location_desc", "")
    character_desc = getattr(ctx, "character_desc", "")
    game_state_tag = getattr(ctx, "game_state_tag", "exploration")
    llm = getattr(ctx, "llm", None)
    captured_epoch = getattr(ctx, "epoch", None)
    epoch_checker = getattr(ctx, "epoch_checker", None)

    def _epoch_valid() -> bool:
        if captured_epoch is None or epoch_checker is None:
            return True
        try:
            return epoch_checker() == captured_epoch
        except Exception:
            return False  # fail closed if epoch cannot be verified

    def _generate() -> None:
        if not _epoch_valid():
            logger.info("[axiom.illustrations] Discarding stale image task (epoch changed).")
            return
        try:
            import uuid as _uuid
            from axiom.epoch import get_session_epoch_manager
            # Write to a unique temporary filename first, then atomically rename to
            # turn_<turn_id>.png ONLY inside guarded_write so a stale async job can
            # never overwrite or delete a newer epoch's valid turn illustration.
            tmp_name = f"turn_{turn_id}.tmp_{_uuid.uuid4().hex[:8]}.png" if captured_epoch is not None else f"turn_{turn_id}.png"
            img_path = svc.generate_turn_image(
                save_id=save_id,
                turn_id=turn_id,
                narrative_text=narrative,
                location_desc=location_desc,
                character_desc=character_desc,
                game_state_tag=game_state_tag,
                cfg=config,
                llm=llm,
                filename=tmp_name,
            )
            if img_path is not None and captured_epoch is not None:
                final_path = Path(img_path).with_name(f"turn_{turn_id}.png")
                mgr = get_session_epoch_manager(save_id)
                with mgr.guarded_write(captured_epoch, epoch_checker) as valid:
                    if not valid:
                        try:
                            Path(img_path).unlink(missing_ok=True)
                        except OSError:
                            pass
                        logger.info("[axiom.illustrations] Discarded stale temp image after epoch change.")
                        return
                    if Path(img_path) != final_path:
                        Path(img_path).replace(final_path)
                        img_path = final_path
            if hasattr(ctx, "image_path"):
                ctx.image_path = img_path
            if hasattr(ctx, "result") and ctx.result is not None:
                ctx.result.image_path = img_path
        except Exception as exc:
            logger.warning("[axiom.illustrations] Post-commit image task failed: %s", exc)


    if hasattr(ctx, "write_batch") and hasattr(ctx.write_batch, "post_commit_callbacks"):
        ctx.write_batch.post_commit_callbacks.append(_generate)
    elif mod_ctx is not None:
        mod_ctx.spawn_job(_generate, name="axiom.illustrations:generate")  # stopped with the mod
    else:
        _generate()


def init(ctx: ModContext) -> None:
    """Entry point for axiom.illustrations mod."""
    svc = get_illustrations_service()

    # 1. Register service
    ctx.register_service("illustrations", svc)

    # 2. Register hook
    ctx.register_hook("axiom.step:after_step", lambda turn_ctx: on_after_step(turn_ctx, ctx))

    # 3. Register prompt section contribution
    ctx.contribute_slot("axiom.turn:prompt_sections", build_illustrations_prompt_section)

    # 4. External store (turn images): truncated by the engine after the SQL
    # rewind is committed; unregistered when the mod is disabled.
    ctx.register_storage(
        "assets",
        rewind_callback=lambda conn, sid, t: svc.truncate_assets(sid, t),
        fork_callback=lambda conn, src, dst, t: svc.fork_assets(src, dst, t),
    )

    # 5. Register settings tab contribution
    try:
        from mods.axiom.illustrations.ui.image_settings_tab import ImageSettingsTab
        ctx.contribute_slot("axiom.ui.qt:settings_tab", ImageSettingsTab)
    except Exception as exc:
        logger.debug("[axiom.illustrations] Could not load ImageSettingsTab: %s", exc)

    def _cleanup() -> None:
        global _SERVICE
        svc._save_roots.clear()
        if _SERVICE is svc:
            _SERVICE = None
        try:
            from mods.axiom.illustrations import storage as _ill_storage
            if _ill_storage._SERVICE_HOLDER and _ill_storage._SERVICE_HOLDER[0] is svc:
                _ill_storage._SERVICE_HOLDER[0] = None
        except Exception:
            pass

    ctx.on_cleanup(_cleanup)

