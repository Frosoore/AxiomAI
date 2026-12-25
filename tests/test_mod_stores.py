"""Mod stores (axiom/kernel/stores.py): found from the address of a site, read, installed from."""
import functools
import http.server
import json
import os
import threading
import time

import pytest

from axiom.kernel import stores
from axiom.kernel.stores import STORE_FILE, NoStoreError, StoreError

TOML = '''[mod]
id = "{id}"
version = "{version}"
axiom_api = {api}
name = "{id}"
description = "A small mod."
author = "Me"
'''


def write_mod(folder, mod_id="me.bitter_cold", version="1.0.0", api=1):
    mod = folder / mod_id
    (mod / "data" / "prompts").mkdir(parents=True, exist_ok=True)
    (mod / "locales").mkdir(exist_ok=True)
    (mod / "mod.toml").write_text(TOML.format(id=mod_id, version=version, api=api), encoding="utf-8")
    (mod / "data" / "prompts" / "cold.md").write_text("It is cold.", encoding="utf-8")
    (mod / "locales" / "fr.json").write_text('{"title": "Grand froid"}', encoding="utf-8")
    return mod


@pytest.fixture
def site(tmp_path):
    """A web site, with a store in its folder `mods/`."""
    root = tmp_path / "site"
    write_mod(root / "mods")
    stores.build_store(root / "mods", "Winter shop", "Mods for the cold.")
    (root / "index.html").write_text("<html>Hello</html>", encoding="utf-8")

    class Quiet(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *_args):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=str(root)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield root, f"http://127.0.0.1:{server.server_port}"
    finally:
        server.shutdown()
        server.server_close()


@pytest.mark.parametrize("typed, first", [
    ("example.org", "https://example.org/axiom-store.json"),
    ("https://example.org/mods/", "https://example.org/mods/axiom-store.json"),
    ("https://example.org/lists/mine.json", "https://example.org/lists/mine.json"),
    ("https://github.com/me/my-mods", "https://raw.githubusercontent.com/me/my-mods/HEAD/axiom-store.json"),
    ("github.com/me/my-mods/tree/main/store",
     "https://raw.githubusercontent.com/me/my-mods/main/store/axiom-store.json"),
    ("https://gitlab.com/me/my-mods", "https://gitlab.com/me/my-mods/-/raw/HEAD/axiom-store.json"),
])
def test_the_list_is_looked_for_where_it_is(typed, first):
    assert stores.possible_addresses(typed)[0] == first


def test_a_page_of_the_site_leads_to_its_store():
    found = stores.possible_addresses("https://example.org/mods/index.html")
    assert found[1:] == ["https://example.org/mods/axiom-store.json", "https://example.org/axiom-store.json"]


def test_a_store_is_added_read_and_forgotten(site):
    _root, url = site
    store = stores.add_store(url + "/mods")
    assert (store.name, store.description) == ("Winter shop", "Mods for the cold.")
    assert stores.added_stores() == [{"address": f"{url}/mods/{STORE_FILE}", "name": "Winter shop"}]
    stores.add_store(f"{url}/mods/")
    assert len(stores.added_stores()) == 1  # the same one

    (line,) = stores.offered(store, "fr")
    assert (line["name"], line["description"], line["state"]) == ("Grand froid", "A small mod.", "new")
    assert stores.remove_store("Winter shop") and stores.added_stores() == []


def test_a_mod_is_installed_then_updated(site):
    from axiom.kernel.loader import get_user_mods_dir
    from axiom.mod_data import check_mod

    root, url = site
    manifest, _outcome, _reason = stores.install_and_start_from_store(url + "/mods", "me.bitter_cold", check_mod)
    assert (get_user_mods_dir() / manifest.id / "data" / "prompts" / "cold.md").is_file()
    assert stores.offered(stores.open_store(url + "/mods"))[0]["state"] == "installed"

    write_mod(root / "mods", version="1.10.0")
    _index, ids = stores.build_store(root / "mods")
    assert ids == ["me.bitter_cold"] * 2  # the former version stays available
    store = stores.open_store(url + "/mods")
    assert store.name == "Winter shop"  # kept
    (line,) = stores.offered(store)
    assert (line["version"], line["state"]) == ("1.10.0", "update")


def test_what_is_not_a_store_is_said(site):
    root, url = site
    with pytest.raises(NoStoreError):
        stores.open_store(url)
    with pytest.raises(NoStoreError):
        stores.open_store("ftp://example.org")
    (root / STORE_FILE).write_text("<html>any page</html>", encoding="utf-8")
    with pytest.raises(NoStoreError):
        stores.open_store(url)
    with pytest.raises(StoreError):  # nobody answers
        stores.open_store("http://127.0.0.1:9")


def test_a_strange_list_does_not_break_the_others(site, tmp_path):
    root, url = site
    good = json.loads((root / "mods" / STORE_FILE).read_text(encoding="utf-8"))["mods"][0]
    secret = tmp_path / "secret.axmod"
    secret.write_bytes(b"x")
    strange = [
        "text", {}, {"id": 3}, {"id": "../up"},
        {**good, "id": "me.odd", "axiom_api": "one", "dependencies": ["x"], "provides": 4, "locales": [1]},
        {**good, "id": "me.local", "download_url": f"file://{secret}"},
        {**good, "id": "me.elsewhere", "download_url": "http://192.168.0.1/reboot"},
        {**good, "id": "axiom.turn"},
        {**good, "id": "me.later", "axiom_api": 99},
    ]
    (root / "mods" / STORE_FILE).write_text(json.dumps({"mods": strange}), encoding="utf-8")
    store = stores.open_store(url + "/mods")
    assert [e.id for e in store.mods] == ["me.odd", "axiom.turn", "me.later"]
    states = {line["id"]: line["state"] for line in stores.offered(store, "fr")}
    assert states == {"me.odd": "new", "axiom.turn": "shipped", "me.later": "incompatible"}
    with pytest.raises(StoreError):  # the file is another mod
        stores.install_and_start_from_store(url + "/mods", "me.odd")


def test_a_changed_file_is_refused(site):
    from axiom.kernel.loader import get_user_mods_dir

    root, url = site
    (archive,) = (root / "mods").glob("*.axmod")
    archive.write_bytes(archive.read_bytes() + b"more")
    with pytest.raises(StoreError, match="integrity"):
        stores.install_and_start_from_store(url + "/mods", "me.bitter_cold")
    assert not (get_user_mods_dir() / "me.bitter_cold").exists()


def test_building_keeps_the_mods_hosted_elsewhere(tmp_path):
    write_mod(tmp_path)
    away = {"id": "me.away", "version": "1.0.0", "sha256": "0", "download_url": "https://example.org/away.axmod"}
    (tmp_path / STORE_FILE).write_text(json.dumps({"name": "Mine", "mods": [away]}), encoding="utf-8")
    index, ids = stores.build_store(tmp_path)
    assert ids == ["me.away", "me.bitter_cold"]
    data = json.loads(index.read_text(encoding="utf-8"))
    assert (data["axiom_store"], data["name"]) == (1, "Mine")
    assert data["mods"][1]["download_url"] == "me.bitter_cold-1.0.0.axmod"
    assert stores.open_store(tmp_path).mods[1].name == "me.bitter_cold"  # tried on this computer first

    (tmp_path / "broken.axmod").write_bytes(b"no")
    with pytest.raises(StoreError, match="broken.axmod"):
        stores.build_store(tmp_path)


def test_from_the_terminal(site, capsys):
    from axiom.cli.main import main

    _root, url = site
    assert main(["mods", "store", "add", url + "/mods"]) == 0
    assert main(["mods", "store", "list"]) == 0
    assert "Winter shop" in capsys.readouterr().out
    assert main(["mods", "search", "cold"]) == 0
    assert "me.bitter_cold" in capsys.readouterr().out
    assert main(["mods", "install", "me.bitter_cold"]) == 0
    assert main(["mods", "install", "me.nobody"]) == 1
    assert main(["mods", "store", "remove", "Winter shop"]) == 0


def test_from_the_browser(site):
    from mods.axiom.ui.web.server import AxiomWebHandler

    _root, url = site
    said = []
    handler = AxiomWebHandler.__new__(AxiomWebHandler)
    handler.send_json = lambda data, code=200: said.append((code, data))
    handler.send_error_json = lambda code, msg: said.append((code, msg))

    handler.handle_api_post("/api/stores/add", {"address": url})
    assert said[-1][0] == 400 and STORE_FILE in said[-1][1]
    handler.handle_api_post("/api/stores/add", {"address": url + "/mods"})
    address = said[-1][1]["address"]
    handler.handle_api_get("/api/stores/mods", f"address={address}")
    assert [m["state"] for m in said[-1][1]["mods"]] == ["new"]
    handler.handle_api_post("/api/stores/install", {"address": url, "mod_id": "me.bitter_cold"})
    assert said[-1][0] == 404  # only from a store that was added
    handler.handle_api_post("/api/stores/install", {"address": address, "mod_id": "me.bitter_cold"})
    assert (said[-1][0], said[-1][1]["mod_id"]) == (200, "me.bitter_cold")
    handler.handle_api_post("/api/stores/remove", {"address": address})
    handler.handle_api_get("/api/stores", "")
    assert said[-1][1] == {"stores": []}


def test_from_the_desktop(site, monkeypatch):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication, QMessageBox, QPushButton

    from mods.axiom.ui.qt.ui.stores_dialog import StoresDialog

    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(QMessageBox, "question", lambda *_a, **_k: QMessageBox.StandardButton.Yes)
    told = []
    for kind in ("information", "warning"):
        monkeypatch.setattr(QMessageBox, kind, lambda *a, **_k: told.append(a[-1]))

    def wait(dialog):
        end = time.monotonic() + 10
        while dialog._task is not None and time.monotonic() < end:
            app.processEvents()
            time.sleep(0.01)
        assert dialog._task is None

    _root, url = site
    dialog = StoresDialog()
    assert dialog._bar.isHidden()
    dialog.address.setText(url)
    dialog.add()
    wait(dialog)
    assert STORE_FILE in dialog.status.text() and dialog.address.text() == url  # to be corrected
    dialog.address.setText(url + "/mods")
    dialog.add()
    wait(dialog)
    assert dialog.which.currentText() == "Winter shop"
    assert dialog.status.text() == "Mods for the cold."
    dialog.search.setText("nothing like it")
    assert dialog._cards.count() == 1  # the stretch
    dialog.search.clear()
    (button,) = [b for b in dialog._cards.itemAt(0).widget().findChildren(QPushButton)]
    button.click()
    wait(dialog)
    assert dialog.installed == ["me.bitter_cold"]
    assert dialog._lines[0]["state"] == "installed"
    dialog.remove()
    assert stores.added_stores() == []
    dialog.deleteLater()
