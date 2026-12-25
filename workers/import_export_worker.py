"""
workers/import_export_worker.py

QThread worker for .axiom archive import and export operations.

Thin Qt shell over the engine (`axiom.package`) : toute la logique de
packaging vit côté moteur (Pilier 2, règle ARCHITECTURE.md). Ce worker ne
fait que déporter l'appel hors du thread principal et traduire le résultat
en signaux Qt.

.axiom v2 = zip de l'arborescence source (TOML/MD) + cache compilé
`.axiom-cache/universe.db`. Les archives v1 (zip de JSON) sont converties
à la volée par `axiom.package.unpack_universe`.

Le mode `import_st` (cartes SillyTavern → .db plat) est indépendant du
format .axiom : le mod `axiom.sillytavern` fait le travail.
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QThread, Signal


class ImportExportWorker(QThread):
    """Handles .axiom pack/unpack entirely off the main thread.

    Signals:
        import_complete(str):       Emitted with the new db_path on success.
        export_complete(str):       Emitted with the output .axiom path.
        progress_update(int, int):  (current_step, total_steps) for progress UI.
        error_occurred(str):        Human-readable error message.
        status_update(str):         Short message for QStatusBar.

    Args:
        mode:        "import" or "export".
        source_path: .axiom file path (import) or .db path (export).
        dest_path:   Target .db directory (import) or output .axiom path (export).
    """

    import_complete = Signal(str)
    export_complete = Signal(str)
    progress_update = Signal(int, int)
    error_occurred = Signal(str)
    status_update = Signal(str)

    def __init__(
        self,
        mode: str,
        source_path: str,
        dest_path: str,
    ) -> None:
        super().__init__()
        self._mode = mode
        self._source_path = source_path
        self._dest_path = dest_path

    # ------------------------------------------------------------------
    # QThread entry point
    # ------------------------------------------------------------------

    def run(self) -> None:
        """Dispatch to the correct task based on mode.  Never raises."""
        try:
            if self._mode == "import":
                self._run_import()
            elif self._mode == "export":
                self._run_export()
            elif self._mode == "import_st":
                self._run_import_st()
            else:
                self.error_occurred.emit(f"Unknown mode: '{self._mode}'")
        except Exception as exc:
            self.error_occurred.emit(f"Unexpected error: {exc}")

    # ------------------------------------------------------------------
    # SillyTavern Import
    # ------------------------------------------------------------------

    def _run_import_st(self) -> None:
        """Parse a SillyTavern card and provision a new Axiom AI universe."""
        from axiom.config import load_config
        from axiom.kernel.loader import is_mod_usable

        if not is_mod_usable("axiom.sillytavern", load_config()):
            self.error_occurred.emit("SillyTavern importer mod (axiom.sillytavern) is disabled in configuration.")
            return

        self.status_update.emit("Importing SillyTavern card...")
        self.progress_update.emit(0, 1)
        try:
            from core.st_parser import import_st_card
            db_path = import_st_card(self._source_path, self._dest_path)
        except Exception as exc:
            self.error_occurred.emit(f"Failed to import card: {exc}")
            return
        self.progress_update.emit(1, 1)
        self.status_update.emit(f"SillyTavern card '{db_path.stem}' imported.")
        self.import_complete.emit(str(db_path))

    # ------------------------------------------------------------------
    # Import
    # ------------------------------------------------------------------

    def _run_import(self) -> None:
        """Unpack a .axiom archive (v1 or v2) into a playable source tree."""
        from axiom.compile import CACHE_DB_NAME, CACHE_DIRNAME, CompileError
        from axiom.package import PackageError, unpack_universe

        self.status_update.emit("Importing universe…")
        total_steps = 2
        self.progress_update.emit(0, total_steps)

        try:
            src_dir = unpack_universe(self._source_path, self._dest_path)
        except (PackageError, CompileError) as exc:
            self.error_occurred.emit(f"Cannot import .axiom file: {exc}")
            return

        self.progress_update.emit(1, total_steps)

        db_path = str(Path(src_dir) / CACHE_DIRNAME / CACHE_DB_NAME)
        self.progress_update.emit(total_steps, total_steps)
        self.status_update.emit(f"Universe '{Path(src_dir).name}' imported.")
        self.import_complete.emit(db_path)

    # ------------------------------------------------------------------
    # Export
    # ------------------------------------------------------------------

    def _run_export(self) -> None:
        """Pack a universe (source tree or flat .db) into a .axiom v2 archive."""
        from axiom.compile import CompileError
        from axiom.library import universe_root_for
        from axiom.package import PackageError, export_db_to_axiom, pack_universe

        self.status_update.emit("Exporting universe…")

        try:
            src_root = universe_root_for(self._source_path)
            if src_root is not None:
                # Univers-dossier : on zippe l'arbo telle quelle (texte = vérité).
                pack_universe(src_root, self._dest_path)
            else:
                # .db plat legacy : decompile → pack (définition seule, comme en v1).
                export_db_to_axiom(self._source_path, self._dest_path)
        except (PackageError, CompileError) as exc:
            self.error_occurred.emit(f"Failed to write .axiom archive: {exc}")
            return

        self.status_update.emit("Universe exported.")
        self.export_complete.emit(self._dest_path)
