"""mods/axiom.living_memory/main.py

Official mod: axiom.living_memory (Living Memory: Facts, Beliefs, Mental Models)
Provides:
1. Symbolic knowledge distillation (facts, observations, mental models).
2. Slot contribution to axiom.turn:prompt_sections (injects recent facts and on-scene entity mental models).
3. Hook axiom.step:after_step (triggers asynchronous living memory distillation with session epoch guard).
4. Service 'living_memory' registration for UI and engine queries.
"""

from __future__ import annotations

from typing import Any, Callable

from axiom.kernel.context import ModContext
from axiom.logger import logger
from axiom.options import SLOT as OPTIONS
from mods.axiom.living_memory.facts import get_facts
from mods.axiom.living_memory.living_memory import get_living_memory_accumulator
from mods.axiom.living_memory.mental_models import get_mental_models
from mods.axiom.living_memory.observations import get_observations


class LivingMemoryService:
    """Public service exposed by axiom.living_memory."""

    def __init__(self) -> None:
        self.accumulator = get_living_memory_accumulator()

    def set_context(self, ctx: Any) -> None:
        if hasattr(self.accumulator, "set_context"):
            self.accumulator.set_context(ctx)

    def get_facts(self, db_path: str, save_id: str, max_turn_id: int | None = None) -> list[Any]:
        return get_facts(db_path, save_id, max_turn_id=max_turn_id)

    def get_observations(self, db_path: str, save_id: str, max_turn_id: int | None = None) -> list[Any]:
        return get_observations(db_path, save_id, max_turn_id=max_turn_id)

    def get_models(self, db_path: str, save_id: str, max_turn_id: int | None = None) -> list[Any]:
        return get_mental_models(db_path, save_id, max_turn_id=max_turn_id)

    def facts_about(self, db_path: str, save_id: str, turn_id: int, question: str, limit: int = 5) -> list[str]:
        """What the story remembers about the words of ``question`` (living mode only)."""
        from axiom.config import load_config, memory_mode_is_living
        from mods.axiom.living_memory.recall import facts_about

        return facts_about(db_path, save_id, turn_id, question, limit) if memory_mode_is_living(load_config()) else []

    def story_so_far(self, db_path: str, save_id: str, turn_id: int) -> str:
        """The story told up to this turn (living mode only), "" before the first pass."""
        from axiom.config import load_config, memory_mode_is_living
        from mods.axiom.living_memory.story import get_story

        return get_story(db_path, save_id, turn_id)[1] if memory_mode_is_living(load_config()) else ""

    def story_told_until(self, db_path: str, save_id: str, turn_id: int) -> int:
        """The last turn that the story so far tells, 0 before the first pass or outside living mode."""
        from axiom.config import load_config, memory_mode_is_living
        from mods.axiom.living_memory.story import get_story

        told, text = get_story(db_path, save_id, turn_id) if memory_mode_is_living(load_config()) else (0, "")
        return told if text else 0

    def extract_now(
        self,
        db_path: str,
        save_id: str,
        turn_id: int,
        llm: Any = None,
        force_catchup: bool = False,
        fallback_llm: Any = None,
    ) -> dict[str, Any]:
        return self.accumulator.run_extract_now(
            db_path,
            save_id,
            turn_id,
            force_catchup=force_catchup,
            llm=llm,
            fallback_llm=fallback_llm,
        )

    def reset(self) -> None:
        self.accumulator.reset()

    def record_turn(
        self,
        db_path: str,
        save_id: str,
        turn_id: int,
        narrative_text: str,
        *,
        llm: Any = None,
        fallback_llm: Any = None,
        epoch: int | None = None,
        epoch_checker: Callable[[], int] | None = None,
    ) -> Any:
        return self.accumulator.record_turn(
            db_path,
            save_id,
            turn_id,
            narrative_text,
            llm=llm,
            fallback_llm=fallback_llm,
            epoch=epoch,
            epoch_checker=epoch_checker,
        )


_LM_SERVICE: LivingMemoryService | None = None


def get_living_memory_service() -> LivingMemoryService:
    global _LM_SERVICE
    if _LM_SERVICE is None:
        _LM_SERVICE = LivingMemoryService()
    return _LM_SERVICE


def build_living_memory_prompt_section(ctx: Any) -> dict[str, Any] | None:
    """Slot handler for axiom.turn:prompt_sections: in living mode, the character
    profiles, beliefs (with trend) and facts relevant to this scene join the memory
    block of the prompt (see recall.py). Errors are reported by the turn (the mod is
    disabled), never hidden."""
    if not getattr(ctx, "db_path", "") or not getattr(ctx, "save_id", ""):
        return None
    from axiom.config import load_config
    from mods.axiom.living_memory.recall import recall_lines

    lines = recall_lines(ctx, load_config())
    if not lines:
        return None
    return {"position": "rag", "text": "\n".join(lines)}


def on_after_step(ctx: Any) -> None:
    """Hook: axiom.step:after_step.
    Records the turn into LivingMemoryAccumulator with session epoch guard.
    """
    db_path = getattr(ctx, "db_path", "")
    save_id = getattr(ctx, "save_id", "")
    turn_id = getattr(ctx, "turn_id", 0)
    narrative = getattr(ctx, "narrative_text", "") or ""
    epoch = getattr(ctx, "epoch", None)
    epoch_checker = getattr(ctx, "epoch_checker", None)

    if not db_path or not save_id or not narrative.strip():
        return

    svc = get_living_memory_service()

    def _accumulate() -> None:
        if epoch is not None and epoch_checker is not None:
            curr_epoch = epoch_checker()
            if epoch != curr_epoch:
                logger.warning(
                    "[axiom.living_memory] Époque de session périmée (%d vs %d). Accumulation ignorée.",
                    epoch,
                    curr_epoch,
                )
                return
        ctx_llm = getattr(ctx, "llm", None)
        from axiom.config import load_config
        chosen_model = str(getattr(load_config(), "memory_fact_model", "") or "").strip()
        explicit_llm = ctx_llm if getattr(ctx, "llm_is_explicit", False) and not chosen_model else None
        svc.record_turn(
            db_path,
            save_id,
            turn_id,
            narrative,
            llm=explicit_llm,
            fallback_llm=ctx_llm,
            epoch=epoch,
            epoch_checker=epoch_checker,
        )

    if hasattr(ctx, "write_batch") and hasattr(ctx.write_batch, "post_commit_callbacks"):
        ctx.write_batch.post_commit_callbacks.append(_accumulate)
    else:
        _accumulate()


def on_narrative_edited(edit: Any) -> None:
    """Hook: axiom.session:on_narrative_edited."""
    get_living_memory_service().accumulator.turn_edited(edit.db_path, edit.save_id, edit.turn_id)


def init(ctx: ModContext) -> None:
    """Entry point for axiom.living_memory mod."""
    svc = get_living_memory_service()
    svc.set_context(ctx)
    ctx.register_service("living_memory", svc)
    ctx.contribute_slot(OPTIONS, {
        "name": "facts", "title": "Long memory kept by the AI", "saves": ["requests"], "normal": True, "light": False,
        "loses": "No summary of the story nor notes on the characters: old events come back less well (online AI, memory on automatic).",
    })

    def _cleanup() -> None:
        svc.set_context(None)
        acc = svc.accumulator
        with acc._lock:
            acc._pending.clear()
            acc._counters.clear()

    ctx.on_cleanup(_cleanup)

    # Register prompt section contribution
    ctx.contribute_slot("axiom.turn:prompt_sections", build_living_memory_prompt_section)

    # Register turn hook
    ctx.register_hook("axiom.step:after_step", on_after_step)
    ctx.register_hook("axiom.session:on_narrative_edited", on_narrative_edited)

    # Register settings tab contribution
    try:
        from mods.axiom.living_memory.ui.memory_settings_tab import MemorySettingsTab
        ctx.contribute_slot("axiom.ui.qt:settings_tab", MemorySettingsTab)
    except Exception as exc:
        logger.debug("[axiom.living_memory] Could not load MemorySettingsTab: %s", exc)

