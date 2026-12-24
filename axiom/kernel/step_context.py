"""axiom/kernel/step_context.py

Unified execution context for turn/step pipelines dispatched by the kernel.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any


class NoTurnPipelineInstalledError(Exception):
    """No active mod provides 'axiom.kernel:execute_step' (playing a turn) or
    'axiom.kernel:regenerate_step' (rewriting its text)."""


@dataclass
class KernelStepContext:
    """Carries full turn/step execution parameters and returns step result."""

    save_id: str
    step: int
    input: str
    db_path: str = ""
    epoch: int = 0
    llm: Any = None
    time_llm: Any = None
    vector_memory: Any = None
    stream_token_callback: Callable[[str], None] | None = None
    temperature: float = 1.12
    top_p: float = 1.0
    min_p: float = 0.1
    dry_multiplier: float = 0.8
    verbosity_level: str = "balanced"
    mode: str = "Normal"
    hero_entity_id: str | None = None
    intents: dict[str, str] = field(default_factory=dict)
    auto_commit: bool = True
    session: Any = None
    #: Set by the pipeline: an `ArbitratorResult` for `execute_step`, the new text (str)
    #: for `regenerate_step`.
    result: Any = None
    #: Conversation history and system prompt prepared by the caller (Session), so the
    #: pipeline mod does not reach into Session internals.
    history: list[Any] | None = None
    system_prompt: str | None = None
    #: Pipeline-specific objects, keyed "<mod_id>:<name>" (e.g. the engine instance a
    #: caller wants the turn mod to use). `axiom.kernel:config` = the AppConfig, for
    #: `regenerate_step`; `axiom.kernel:aux_llm` (light model or None) and
    #: `axiom.kernel:on_status` (callable(str) or None), for `collect_intents`.
    extras: dict[str, Any] = field(default_factory=dict)

    @property
    def turn_id(self) -> int:
        return self.step

    @property
    def step_id(self) -> int:
        return self.step
