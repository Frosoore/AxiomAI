"""axiom/turn_contract.py

Contract of a narrative turn: what `Session` gives a turn pipeline mod (`axiom.turn`,
`axiom.minimal_chat`, or a third-party one), `TurnStepContext`, and what the mod puts in
its `result`, `TurnResult`. The turn itself lives in the mods.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from axiom.kernel.step_context import KernelStepContext


@dataclass
class TurnStepContext(KernelStepContext):
    """A narrative turn to play (`result`: a `TurnResult`), a variant of a played turn to
    write (`result`: the text), or the actions of the characters to collect."""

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
    #: Action of each character this turn, by entity id.
    intents: dict[str, str] = field(default_factory=dict)
    #: Conversation history and system prompt prepared by the caller (Session), so the
    #: pipeline mod does not reach into Session internals.
    history: list[Any] | None = None
    system_prompt: str | None = None
    #: The caller's AppConfig, for `regenerate_step`.
    config: Any = None
    #: Light model of the caller (or None) and status messages, for `collect_intents`.
    aux_llm: Any = None
    on_status: Callable[[str], None] | None = None


@dataclass
class TurnResult:
    """The complete output of one narrative turn.

    Attributes:
        narrative_text:   The prose to display to the player.  Always present.
        applied_changes:  State changes that passed validation and were persisted.
        rejected_changes: State changes that failed validation, each augmented
                          with a "reason" key explaining the failure.
        triggered_rules:  Rule actions fired as a consequence of applied changes.
        rule_chain_warning: True if the rules engine reached its iteration limit,
                            indicating a possible infinite loop in creator rules.
        game_state_tag:   The ambiance tag returned by the LLM (e.g. 'exploration').
        player_entity_id: The ID of the player who sent the message for this turn.
        image_path:       The file path of the generated image for this turn.

    """

    narrative_text: str
    applied_changes: list[dict[str, Any]] = field(default_factory=list)
    rejected_changes: list[dict[str, Any]] = field(default_factory=list)
    inventory_changes: list[dict[str, Any]] = field(default_factory=list)
    applied_modifiers: list[dict[str, Any]] = field(default_factory=list)
    triggered_rules: list[dict[str, Any]] = field(default_factory=list)
    rule_chain_warning: bool = False
    game_state_tag: str = "exploration"
    player_entity_id: str = "player"
    elapsed_minutes: int = 1
    scene_pace: str = "deliberate"
    lore_hits: list[dict[str, Any]] = field(default_factory=list)
    image_path: str | None = None
    #: Absolute in-game time (minutes) after this turn — i.e. the value written
    #: to the Timeline. Lets the GUI refresh its clock without a main-thread DB
    #: read (see ui/tabletop_view._on_turn_complete).
    in_game_time: int = 0
    batch: Any = None
    #: Mods disabled during this turn because one of their contributions raised
    #: (mod_id -> reason); the turn went on without them.
    faulted_mods: dict[str, str] = field(default_factory=dict)
