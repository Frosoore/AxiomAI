"""
main.py

Axiom AI application entry point.

Bootstraps the QApplication, installs a global exception handler, and
launches the MainWindow.  Contains zero business logic.
"""

import logging
import os
import sys
import traceback
from pathlib import Path

# Ensure the project root is on sys.path so all packages resolve correctly.
sys.path.insert(0, str(Path(__file__).parent))

from PySide6.QtWidgets import QApplication, QMessageBox
from PySide6.QtCore import Qt

from axiom.logger import logger, enable_debug_mode, is_debug

_DARK_QSS: str = """
/* ── Global Catppuccin Mocha ───────────────────────────────── */
QWidget {
    background-color: #1e1e2e;
    color: #cdd6f4;
    font-size: 11pt;
    font-family: "Inter", "Segoe UI", "Noto Sans", sans-serif;
}
.QWidget { background: transparent; }  /* plain holders show the panel behind them */

/* ── Main window / frames ───────────────────────────────────── */
QMainWindow, QDialog {
    background-color: #1e1e2e;
}

QLabel {
    background: transparent;
}

QFrame[frameShape="5"],
QFrame[frameShape="4"] {
    background-color: #181825;
    border: 1px solid #313244;
    border-radius: 8px;
}

/* ── Buttons ────────────────────────────────────────────────── */
QPushButton {
    background-color: #313244;
    color: #cdd6f4;
    border: 1px solid #45475a;
    border-radius: 8px;
    padding: 5px 16px;
    min-height: 24px;
}
QPushButton:hover {
    background-color: #45475a;
}
QPushButton:pressed {
    background-color: #585b70;
}
QPushButton:disabled {
    background-color: #181825;
    color: #585b70;
    border: 1px solid #313244;
}

/* ── Text inputs ────────────────────────────────────────────── */
QLineEdit, QTextEdit, QPlainTextEdit {
    background-color: #181825;
    color: #cdd6f4;
    border: 1px solid #313244;
    border-radius: 6px;
    padding: 6px 10px;
    selection-background-color: #585b70;
    font-size: 11pt;
}
QLineEdit:focus, QTextEdit:focus, QPlainTextEdit:focus {
    border: 1px solid #89b4fa;
}

/* ── Tabs ───────────────────────────────────────────────────── */
QTabWidget::pane {
    border: 1px solid #313244;
    border-radius: 12px;
    background-color: #181825;
}
QTabBar { qproperty-drawBase: 0; }
QTabBar::tab {
    background-color: transparent;
    color: #a6adc8;
    padding: 7px 14px;
    border-radius: 8px;
    margin: 0 4px 6px 0;
}
QTabBar::tab:selected {
    background-color: #313244;
    color: #89b4fa;
}
QTabBar::tab:hover:!selected {
    color: #cdd6f4;
}

/* ── Scroll bars ────────────────────────────────────────────── */
QScrollBar:vertical {
    background: #1e1e2e;
    width: 12px;
    margin: 0;
}
QScrollBar::handle:vertical {
    background: #313244;
    min-height: 30px;
    border-radius: 6px;
}
QScrollBar::handle:vertical:hover {
    background: #45475a;
}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0;
}
QScrollBar:horizontal {
    background: #1e1e2e;
    height: 12px;
}
QScrollBar::handle:horizontal {
    background: #313244;
    border-radius: 6px;
}

/* ── Splitter ───────────────────────────────────────────────── */
QSplitter::handle {
    background-color: transparent;
}

/* ── Status bar ─────────────────────────────────────────────── */
QStatusBar {
    background-color: #181825;
    color: #a6adc8;
    border-top: 1px solid #313244;
}

/* ── Menu bar ───────────────────────────────────────────────── */
QMenuBar {
    background-color: #11111b;
    color: #cdd6f4;
    border-bottom: 1px solid #313244;
    padding: 4px 8px;
}
QMenuBar::item {
    background: transparent;
    padding: 5px 12px;
    border-radius: 6px;
}
QMenuBar::item:selected {
    background-color: #313244;
}
QMenu {
    background-color: #181825;
    color: #cdd6f4;
    border: 1px solid #313244;
}
QMenu::item { padding: 7px 22px; }
QMenu::item:selected {
    background-color: #313244;
}
QMenu::separator { height: 1px; background: #313244; margin: 4px 8px; }

/* ── Group boxes ────────────────────────────────────────────── */
QGroupBox {
    border: 1px solid #313244;
    border-radius: 8px;
    margin-top: 16px;
    padding-top: 12px;
    font-weight: bold;
    color: #89b4fa;
}
QGroupBox::title {
    subcontrol-origin: margin;
    subcontrol-position: top left;
    padding: 0 8px;
    color: #89b4fa;
}

/* ── Labels ─────────────────────────────────────────────────── */
QLabel {
    color: #cdd6f4;
}

/* ── List / combo widgets ───────────────────────────────────── */
QListWidget, QListView {
    background-color: #181825;
    color: #cdd6f4;
    border: 1px solid #313244;
    border-radius: 8px;
    outline: none;
}
QAbstractItemView {
    alternate-background-color: #25253a;
}
QListWidget::item { padding: 6px 8px; }
QListWidget::item:selected {
    background-color: #313244;
    color: #89b4fa;
    border-radius: 4px;
}
QComboBox {
    background-color: #181825;
    color: #cdd6f4;
    border: 1px solid #313244;
    border-radius: 6px;
    padding: 6px 12px;
}
QComboBox::drop-down {
    border: none;
    width: 26px;
}
QComboBox::down-arrow { image: url("CHEVRON"); width: 12px; height: 12px; }
QComboBox QAbstractItemView {
    background-color: #181825;
    color: #cdd6f4;
    selection-background-color: #313244;
    border: 1px solid #313244;
}

/* ── Spinbox ────────────────────────────────────────────────── */
QSpinBox, QDoubleSpinBox {
    background-color: #181825;
    color: #cdd6f4;
    border: 1px solid #313244;
    border-radius: 6px;
    padding: 4px 8px;
}

/* ── Progress bar ───────────────────────────────────────────── */
QProgressBar {
    background-color: #181825;
    border: 1px solid #313244;
    border-radius: 8px;
    text-align: center;
    color: #cdd6f4;
}
QProgressBar::chunk {
    background-color: #89b4fa;
    border-radius: 6px;
}

/* ── Chat display ───────────────────────────────────────────── */
ChatDisplayWidget QTextEdit {
    background-color: #11111b;
    border-radius: 8px;
    padding: 8px 12px;
}
ChatDisplayWidget QTextBrowser { background: transparent; border: none; padding: 0; }
QCheckBox, QRadioButton { background: transparent; }
QCheckBox::indicator, QRadioButton::indicator, QListView::indicator {
    width: 14px; height: 14px; border: 1px solid #7f849c; background: #181825; border-radius: 3px;
}
QRadioButton::indicator { border-radius: 8px; }
QCheckBox::indicator:checked, QRadioButton::indicator:checked, QListView::indicator:checked {
    background: #89b4fa; border: 1px solid #cdd6f4;
}

/* ── Looks (mods/axiom.ui.qt/ui/theme.py) ───────────────────── */
QFrame[look="card"] { background-color: #181825; border: 1px solid #313244; border-radius: 12px; }
QFrame[look="accent"] { background-color: #232840; border: 1px solid #89b4fa; border-radius: 12px; }
QFrame[look="row"] { background-color: #11111b; border: 1px solid #313244; border-radius: 8px; }
QLabel[look="title"] { font-size: 18pt; font-weight: 600; }
QLabel[look="heading"] { font-size: 12pt; font-weight: 600; }
QLabel[look="name"] { font-size: 13pt; font-weight: 600; color: #89b4fa; }
QLabel[look="muted"] { color: #a6adc8; font-size: 10pt; }
QPushButton[look="primary"] {
    background-color: #89b4fa; color: #11111b; border: 1px solid #89b4fa; font-weight: 600;
}
QPushButton[look="primary"]:hover { background-color: #a5c6fb; }
QPushButton[look="primary"]:pressed { background-color: #74a0ea; }
QPushButton[look="primary"]:disabled { background-color: #313244; color: #7f849c; border-color: #45475a; }
QPushButton[look="danger"] { color: #f38ba8; }
QPushButton[look="link"] {
    background: transparent; border: none; color: #89b4fa; padding: 2px 0; text-align: left;
}
QPushButton[look="link"]:hover { text-decoration: underline; }
QPushButton[look="quiet"] { background: transparent; border: none; color: #a6adc8; padding: 2px 8px; }
QPushButton[look="quiet"]:checked { background-color: #313244; color: #89b4fa; }
QLabel[look="note"] { background-color: #3b3426; color: #f9e2af; border-radius: 8px; padding: 8px 12px; }
QPushButton[look="quiet"]:hover { background-color: #313244; }
QPushButton[look="small"] { padding: 4px 12px; font-size: 10pt; }
QPushButton[look="way"] { text-align: left; padding: 5px 12px; }
QListWidget[look="nav"], QListWidget[look="nav"]:focus { background: transparent; border: none; }
QTabWidget[look="pages"]::pane { border: none; }
QListView[look="rows"], QListView[look="rows"]:focus { background: transparent; border: none; }
QListWidget[look="nav"]::item { padding: 8px 12px; border-radius: 8px; color: #a6adc8; }
QListWidget[look="nav"]::item:disabled { color: #7f849c; padding: 14px 12px 4px 12px; }
QListWidget[look="nav"]::item:hover:!selected:!disabled { color: #cdd6f4; }
QListWidget[look="nav"]::item:selected { background-color: #313244; color: #89b4fa; }
QListWidget[look="nav"]::item:selected:focus { border: 1px solid #f9e2af; }
QPushButton[look="choice"] { text-align: left; padding: 10px 14px; border-radius: 10px; background-color: #11111b; }
QPushButton[look="choice"]:checked { background-color: #232840; border: 1px solid #89b4fa; color: #89b4fa; }
QLabel[look="value"] { color: #a6e3a1; }
QLabel[look="good"] { color: #a6e3a1; }
QLabel[look="bad"] { color: #f38ba8; }
QLabel[look="place"] { font-size: 12pt; font-weight: 600; color: #f9e2af; }
QFrame[look="line"] { background-color: #313244; max-height: 1px; min-height: 1px; border: none; }
QTabWidget[look="side"]::pane { border: none; background: transparent; }
QTabWidget[look="side"] QTabBar::tab { padding: 6px 8px; font-size: 10pt; }
QPushButton[look="pill"], QPushButton[look="pill-off"] {
    border: none; border-radius: 10px; padding: 3px 12px; margin: 5px 14px; font-size: 10pt;
    background-color: #253a30; color: #a6e3a1;
}
QPushButton[look="pill-off"] { background-color: #3d3628; color: #f9e2af; }
QPushButton:focus, QCheckBox:focus, QTabBar:focus { outline: none; }
QPushButton:focus { border: 1px solid #f9e2af; }
""".replace("CHEVRON", (Path(__file__).parent / "assets" / "chevron.svg").as_posix())


def _install_exception_hook() -> None:
    """Install a global sys.excepthook to catch unhandled exceptions.

    Any exception that escapes Qt's event loop is:
      1. Written to ~/.cache/AxiomAI/crash_YYYYMMDD_HHMMSS.log with system metadata
      2. Logged to the persistent axiom_ai.log
      3. Shown to the user in a QMessageBox.critical
      4. Exits the application with code 1
    """
    import platform
    from datetime import datetime

    def _hook(exc_type, exc_value, exc_tb):
        now = datetime.now()
        timestamp = now.isoformat()
        file_timestamp = now.strftime("%Y%m%d_%H%M%S")
        from axiom import paths as axiom_paths
        crash_log = axiom_paths.get_app_cache_dir() / f"crash_{file_timestamp}.log"
        
        py_ver = sys.version.replace("\n", " ")
        plat = platform.platform()
        
        tb_str = "".join(traceback.format_exception(exc_type, exc_value, exc_tb))
        
        header = (
            f"Axiom AI Crash Report\n"
            f"==================\n"
            f"Timestamp: {timestamp}\n"
            f"Python:    {py_ver}\n"
            f"Platform:  {plat}\n\n"
            f"Traceback:\n"
        )
        
        report = header + tb_str

        # 1. Log to persistent log
        logger.critical(f"FATAL UNHANDLED EXCEPTION: {exc_value}\n{tb_str}")

        # 2. Write dedicated crash log
        try:
            crash_log.parent.mkdir(parents=True, exist_ok=True)
            crash_log.write_text(report, encoding="utf-8")
        except OSError:
            pass 

        # 3. Show dialog if QApplication exists
        app = QApplication.instance()
        if app is not None:
            QMessageBox.critical(
                None,
                "Axiom AI — Unexpected Error",
                f"<b>An unexpected error occurred:</b><br><br>"
                f"<code>{exc_type.__name__}: {exc_value}</code><br><br>"
                f"A crash log has been saved to:<br>"
                f"<code>{crash_log}</code><br><br>"
                "Please report this issue.",
            )
        sys.exit(1)

    sys.excepthook = _hook


def _make_wheel_guard():
    """Return an application-wide event filter that blocks wheel events on
    spinboxes and comboboxes unless the user has explicitly clicked into them.

    Without this, hovering a QSpinBox/QDoubleSpinBox/QComboBox and scrolling
    changes its value instead of scrolling the parent scroll area. The widget
    only accepts wheel input after the user clicks into it.

    Installed with ``app.installEventFilter`` — NOT as a ``QApplication.notify``
    override: a Python ``notify()`` runs for events of EVERY thread, including
    Qt's internal ones (e.g. the ``QAudioContext`` thread spawned by
    ``QMediaPlayer``), and deadlocks on the GIL while the main thread is still
    inside a C++ constructor → the window never opens. An application-level
    event filter only sees main-thread objects, which is all we need here.
    """
    from PySide6.QtCore import QEvent, QObject
    from PySide6.QtWidgets import QAbstractScrollArea, QAbstractSpinBox, QComboBox
    from PySide6.QtGui import QWheelEvent

    _WHEEL_BLOCKED = (QAbstractSpinBox, QComboBox)
    _clicked: set[int] = set()

    class _WheelGuard(QObject):
        def eventFilter(self, receiver, event):
            t = event.type()
            if t == QEvent.Type.MouseButtonPress:
                w = receiver
                while w is not None:
                    if isinstance(w, _WHEEL_BLOCKED):
                        _clicked.add(id(w))
                        break
                    w = w.parent()
            elif t == QEvent.Type.Wheel:
                w = receiver
                while w is not None:
                    if isinstance(w, _WHEEL_BLOCKED):
                        if id(w) not in _clicked:
                            # Forward event to nearest scroll‑area viewport
                            # instead of swallowing — parent pane still scrolls.
                            parent = w.parent()
                            while parent is not None:
                                if isinstance(parent, QAbstractScrollArea):
                                    vp = parent.viewport()
                                    clone = QWheelEvent(event)
                                    QApplication.sendEvent(vp, clone)
                                    break
                                parent = parent.parent()
                            return True
                        break
                    w = w.parent()
            elif t == QEvent.Type.FocusOut:
                if isinstance(receiver, _WHEEL_BLOCKED):
                    _clicked.discard(id(receiver))
            return False

    return _WheelGuard()


def main() -> None:
    """Application entry point."""
    # Parse --debug before Qt consumes sys.argv
    if "--debug" in sys.argv:
        sys.argv.remove("--debug")
        enable_debug_mode()

    # Phase 1: Robust Startup Validation
    # We run a quick check of imports and core components before starting Qt.
    from debug.startup_check import run_checks
    try:
        run_checks()
    except SystemExit as exc:
        # startup_check already printed the error and called sys.exit(code)
        code = exc.code
        return int(code) if isinstance(code, int) and code != 0 else 1
    except Exception as exc:
        print(f"CRITICAL: Startup check failed with an unexpected error: {exc}")
        return 1

    _install_exception_hook()
    if "--safe-mode" in sys.argv:
        from axiom.kernel.loader import set_safe_mode
        set_safe_mode(True)
        logger.warning("Safe mode requested via command line: interface + providers + minimal chat only.")
    logger.info("Application starting...")
    if is_debug():
        logger.debug("Debug mode enabled — verbose console output active.")

    # The search model of the memory runs on worker threads: its native libraries are loaded
    # here, on the main thread (off it, under Qt, such a load has crashed the process).
    from axiom.memory import preload_embedding_runtime
    if preload_embedding_runtime():
        logger.info("Embedding runtime pre-loaded on main thread.")
    else:
        logger.warning("Embedding runtime not pre-loaded (memories are searched by keywords).")

    # TICKET-062 : the bundled default universe (Myria) is offered to the
    # library on first launch, before the Hub's first discovery.
    from core.bundled_universes import install_bundled_universes
    install_bundled_universes()

    # The process modpack: bootstrapped once, shared by the UI and every Session (D-4).
    # The Qt interface is a mod: it starts only if it really loaded (its turn
    # pipeline included), not just because its box is checked.
    from axiom.config import load_config
    from axiom.kernel.loader import get_kernel_registry, interface_unavailable_message
    cfg = load_config()
    get_kernel_registry(cfg)

    err_msg = interface_unavailable_message("axiom.ui.qt")
    if err_msg is not None:
        logger.error(err_msg)
        print(f"\n[Axiom AI] {err_msg}\n", file=sys.stderr)
        try:
            _app = QApplication.instance() or QApplication(sys.argv)
            QMessageBox.critical(None, "Axiom AI — Interface unavailable", err_msg)
        except Exception:
            logger.exception("Could not show the 'interface unavailable' dialog")
        return 1

    app = QApplication.instance() or QApplication(sys.argv)
    # Keep a reference on the app so the filter isn't garbage-collected.
    app._wheel_guard = _make_wheel_guard()
    app.installEventFilter(app._wheel_guard)
    app.setStyle("Fusion")
    app.setApplicationName("Axiom AI")
    app.setApplicationDisplayName("Axiom AI — AI Role Playing Game")

    # Set Window Icon
    from PySide6.QtGui import QIcon
    icon_path = Path(__file__).parent / "assets" / "icon.svg"
    if icon_path.exists():
        app.setWindowIcon(QIcon(str(icon_path)))

    app.setStyleSheet(_DARK_QSS)

    # Lazy-import MainWindow after safe-mode and interface availability checks.
    from mods.axiom.ui.qt.ui.main_window import MainWindow
    window = MainWindow()
    window.show()

    # GUI-only: if its native runtime failed to load (typically a missing
    # Visual C++ Redistributable on Windows), tell the user how to fix it. The
    # engine already degraded silently; this surfaces the actionable link.
    from mods.axiom.ui.qt.ui.runtime_check import maybe_warn_missing_runtime
    maybe_warn_missing_runtime(window)

    code = app.exec()
    if not window.finish_background_work():
        # An AI request still hangs: tearing down its thread would abort the program.
        logging.shutdown()
        os._exit(code)
    return code


if __name__ == "__main__":
    sys.exit(main() or 0)

