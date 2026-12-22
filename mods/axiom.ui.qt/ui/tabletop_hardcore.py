"""
ui/tabletop_hardcore.py

Hardcore mode mixin for TabletopView.

Provides the Player_Death detection and safe deletion sequence as a
mixin class so tabletop_view.py stays under 500 lines.

THREADING RULE: _start_hardcore_deletion() runs entirely on the main thread
to destroy Python objects before HardcoreWorker starts.  HardcoreWorker
then performs all I/O off the main thread.
"""

from __future__ import annotations

import gc
from pathlib import Path

from PySide6.QtCore import Slot
from PySide6.QtWidgets import QMessageBox

from axiom.db_helpers import load_saves
from workers.hardcore_worker import HardcoreWorker
from core.localization import tr


class HardcoreMixin:
    """Mixin that adds Hardcore mode logic to TabletopView.

    Requires the host class to have:
        _db_path, _save_id, _narrative_worker,
        _db_worker, _vector_worker, _arbitrator, _chronicler, _llm,
        _vector_memory, _chat, _main_window, _hardcore_worker
    """

    def _check_for_player_death(self, result: object) -> None:
        """Check triggered rules for Player_Death and handle Hardcore mode.

        Args:
            result: ArbitratorResult from the completed turn.
        """
        triggered = getattr(result, "triggered_rules", [])
        from axiom.session import is_player_death_triggered
        death_triggered = is_player_death_triggered(triggered)
        if not death_triggered:
            return

        saves = load_saves(self._db_path)
        save_info = next(
            (s for s in saves if s["save_id"] == self._save_id), None
        )
        if not save_info or save_info.get("difficulty") != "Hardcore":
            return  # Normal mode - no automatic deletion

        # Hardcore death confirmed
        self._chat.set_send_enabled(False)
        reply = QMessageBox.critical(
            self,
            tr("death_title"),
            tr("death_text"),
            QMessageBox.Ok,
        )
        if reply == QMessageBox.Ok:
            self._start_hardcore_deletion()

    def _start_hardcore_deletion(self) -> None:
        """Safely release all connections and start HardcoreWorker."""
        self._main_window.on_status_update(tr("releasing_connections"))

        # Step 1: Stop all running workers
        # (B4 : _chronicler_worker retiré — le Chronicler tourne dans le moteur.
        # Garde hasattr : _db_worker est un QObject à pool, pas un QThread —
        # l'ancien `worker.isRunning()` aurait levé AttributeError ici.)
        for worker in [
            getattr(self, "_narrative_worker", None),
            getattr(self, "_db_worker", None),
            getattr(self, "_vector_init_worker", None),
            getattr(self, "_vector_update_worker", None),
            getattr(self, "_vector_worker", None),
        ]:
            if worker is not None and hasattr(worker, "isRunning") and worker.isRunning():
                worker.quit()
                worker.wait(3000)

        # Step 2: Destroy backend object references
        self._arbitrator = None
        self._chronicler = None
        self._llm = None
        self._vector_memory = None

        # Step 3: Force GC
        gc.collect()

        # Step 4: Start HardcoreWorker
        from axiom import paths
        vector_persist_dir = str(
            paths.get_vector_dir() / self._save_id
        )
        self._hardcore_worker = HardcoreWorker(
            db_path=self._db_path,
            save_id=self._save_id,
            universe_dir=str(Path(self._db_path).parent),
            vector_persist_dir=vector_persist_dir,
        )
        self._hardcore_worker.deletion_complete.connect(
            self._on_hardcore_deletion_complete
        )
        self._hardcore_worker.deletion_failed.connect(
            self._on_hardcore_deletion_failed
        )
        self._hardcore_worker.status_update.connect(
            self._main_window.on_status_update
        )
        self._hardcore_worker.start()

    @Slot()
    def _on_hardcore_deletion_complete(self) -> None:
        """Navigate to Hub after successful deletion."""
        QMessageBox.information(
            self,
            tr("save_deleted_title"),
            tr("save_deleted_text"),
        )
        self._main_window.show_hub()

    @Slot(str)
    def _on_hardcore_deletion_failed(self, reason: str) -> None:
        """Show deletion failure and re-enable navigation."""
        QMessageBox.critical(
            self,
            tr("deletion_failed_title"),
            tr("deletion_failed_text", reason=reason),
        )
        self._main_window.on_status_update(
            tr("error") # Generic fallback
        )
