"""
workers/narrative_worker.py

QThread shell around the headless engine's `Session.take_turn()` (Pilier 1, Étape 7).

The worker no longer drives the Arbitrator directly: it is a pure threading
*coquille* that runs `Session.take_turn()` off the main thread and re-emits the
session's progress callbacks as Qt signals.  All engine logic — Companion hero
decision, history reconstruction from the Event_Log, prompt building, LLM calls,
SQLite writes and VectorMemory embedding — now lives in `axiom.Session`, the
single turn machine shared by the GUI and the (headless) CLI.

THREADING RULE: ALL LLM calls, ALL SQLite writes, and ALL VectorMemory
embedding that occur during a turn happen here — inside `Session.take_turn`,
executed on this thread — never on the main thread.
"""

from __future__ import annotations

from collections.abc import Callable
from functools import partial

from PySide6.QtCore import QThread, Signal

from axiom.backends.base import LLMConnectionError
from axiom.session import Session
from axiom.world_map import TravelError
from core.localization import tr


class NarrativeWorker(QThread):
    """Runs one complete `Session` turn off the main thread.

    The signal contract with the GUI is unchanged from the pre-Étape-7 worker,
    so `ui/tabletop_view.py` keeps the same connections.

    Signals:
        token_received(str):         Streamed narrative tokens (on_token).
        hero_decision_received(str): Companion Hero's decided action (on_hero_decision).
        turn_complete(object):       The TurnResult dataclass instance.
        error_occurred(str):         Human-readable error string.
        status_update(str):          Short message for QStatusBar (on_status).
    """

    token_received = Signal(str)
    hero_decision_received = Signal(str)
    turn_complete = Signal(object)
    error_occurred = Signal(str)
    status_update = Signal(str)

    def __init__(
        self,
        make_session: Callable[[], Session],  # called on this thread: it may contact the AI
        action: object,  # PlayerAction (.text, .player_id) — solo/Companion
        *,
        intents: dict[str, str] | None = None,  # Multiplayer: {player_id: text}
        replace_turn: int | None = None,  # the action replaces the message of that turn
        travel_to: str = "",  # id of the place chosen on the map
        temperature: float | None = None,
        top_p: float | None = None,
        min_p: float | None = None,
        dry_multiplier: float | None = None,
        verbosity: str = "balanced",
    ) -> None:
        super().__init__()
        self._make_session = make_session
        self._replace_turn = replace_turn
        self._travel_to = travel_to
        self.travel_refused = False
        self._action = action
        self._intents = intents
        self._temperature = temperature
        self._top_p = top_p
        self._min_p = min_p
        self._dry_multiplier = dry_multiplier
        self._verbosity = verbosity

    def run(self) -> None:
        """Execute one Session turn.  Never raises.

        Solo/Companion: `Session.take_turn` decides the Companion hero action
        (when in Companion mode), rebuilds history from the Event_Log, streams
        tokens and emits its own "Ready." status. Multiplayer (`intents` given):
        `Session.take_turn_multiplayer` resolves every player's intent in a
        single simultaneous tick. We forward callbacks to Qt signals either way.
        """
        try:
            session = self._make_session()
            if self._intents is not None:
                result = session.take_turn_multiplayer(
                    self._intents,
                    on_token=self.token_received.emit,
                    on_status=self.status_update.emit,
                    temperature=self._temperature,
                    top_p=self._top_p,
                    min_p=self._min_p,
                    dry_multiplier=self._dry_multiplier,
                    verbosity_level=self._verbosity,
                )
            else:
                play = (
                    partial(session.take_turn, **({"travel_to": self._travel_to} if self._travel_to else {}))
                    if self._replace_turn is None
                    else partial(session.replace_player_message, self._replace_turn)
                )
                result = play(
                    self._action.text,
                    player_id=self._action.player_id,
                    on_token=self.token_received.emit,
                    on_status=self.status_update.emit,
                    on_hero_decision=self.hero_decision_received.emit,
                    temperature=self._temperature,
                    top_p=self._top_p,
                    min_p=self._min_p,
                    dry_multiplier=self._dry_multiplier,
                    verbosity_level=self._verbosity,
                )
            self.turn_complete.emit(result)

        except LLMConnectionError as exc:
            self.error_occurred.emit(str(exc))  # says what happened and what to do
            self.status_update.emit("LLM connection error.")
        except TravelError as exc:
            self.travel_refused = True
            self.error_occurred.emit(tr(f"travel_{exc.code}"))
            self.status_update.emit("Ready.")
        except (Exception, SystemExit) as exc:
            self.error_occurred.emit(f"Unexpected error during turn: {exc}")
            self.status_update.emit("Error.")
