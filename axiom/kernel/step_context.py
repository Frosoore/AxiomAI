"""axiom/kernel/step_context.py

Unified execution context for turn/step pipelines dispatched by the kernel.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


class NoTurnPipelineInstalledError(Exception):
    """No active mod provides 'axiom.kernel:execute_step' (playing a turn) or
    'axiom.kernel:regenerate_step' (rewriting its text)."""


@dataclass
class KernelStepContext:
    """One step handed to the installed pipeline, which returns its `result`.

    Knows nothing of what a step is made of: the data of a narrative turn are in the
    subclass `axiom.turn_contract.TurnStepContext`, the one Axiom actually sends."""

    save_id: str
    step: int
    input: str
    db_path: str = ""
    epoch: int = 0
    auto_commit: bool = True
    session: Any = None
    #: Set by the pipeline.
    result: Any = None
    #: Pipeline-specific objects, keyed "<mod_id>:<name>" (e.g. the engine instance a
    #: caller wants the turn mod to use).
    extras: dict[str, Any] = field(default_factory=dict)

    @property
    def turn_id(self) -> int:
        return self.step

    @property
    def step_id(self) -> int:
        return self.step
