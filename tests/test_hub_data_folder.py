"""The library of the desktop application is the data folder in use."""

from __future__ import annotations

from types import SimpleNamespace


def test_the_library_follows_the_data_folder(qtbot, tmp_path, monkeypatch):
    """With AXIOM_DATA_DIR, the home screen used to look in the usual folder and show no world."""
    monkeypatch.setenv("AXIOM_DATA_DIR", str(tmp_path / "elsewhere"))
    from mods.axiom.ui.qt.ui.hub_view import HubView

    view = HubView(SimpleNamespace(on_status_update=lambda _text: None))
    qtbot.addWidget(view)
    assert view._LIBRARY_DIR == str(tmp_path / "elsewhere" / "universes")
