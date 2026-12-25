"""
ui/mods_dialog.py

Graphical Mods Manager dialog for Axiom AI.
Allows users to:
- View all installed official and third-party mods (.axmod archives and directories).
- Enable and disable mods with immediate config persistence.
- Inspect mod metadata, short descriptions, and categorized system impacts
  (what hooks, slots, patches, services, and tables it modifies).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from PySide6.QtCore import QModelIndex, Qt, QUrl, Slot
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QFileDialog,
    QDialog,
    QDialogButtonBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from axiom.cli.mods_cmd import discover_installed_mods
from axiom.config import load_config, save_config
from axiom.kernel.loader import (
    disable_mod_hot,
    get_user_mod_order,
    is_mod_active,
    is_mod_enabled,
    is_mod_enabled_in_config,
    is_safe_mode,
    set_mod_enabled,
    set_user_mod_order,
)
from axiom.kernel.manifest import ModManifest
from axiom.mod_groups import GROUPS, mod_group
from .theme import look
from .widgets.advanced_section import AdvancedSection
from .widgets.mod_row import ABOUT, HEADING, ON, SIDE, ModRow
from core.localization import tr


def categorize_mod(manifest: ModManifest) -> tuple[str, str]:
    """Return a tuple of (category_label, icon_emoji) for a mod manifest."""
    provides = manifest.ordering.provides
    mid = manifest.id.lower()

    if "world" in mid or "world_model" in provides:
        return (tr("category_world_model"), "🌍")
    if "turn" in mid or "turn_pipeline" in provides:
        return (tr("category_turn_pipeline"), "🔄")
    if "time" in mid or "time" in provides:
        return (tr("category_time"), "⏳")
    if "inventory" in mid or "inventory" in provides:
        return (tr("category_inventory"), "🎒")
    if "rag" in mid or "living_memory" in mid or "memory" in mid:
        return (tr("category_memory"), "🧠")
    if "providers" in mid or "driver" in mid or "llm" in mid:
        return (tr("category_providers"), "🤖")
    if "illustrations" in mid or "images" in mid or "art" in mid:
        return (tr("category_illustrations"), "🎨")
    if "ui" in mid or "cli" in mid:
        return (tr("category_ui"), "🖥️")
    if "stat_dynamics" in mid or "dynamics" in mid or "stats" in provides:
        return (tr("category_mechanics"), "⚙️")
    if manifest.contributes.patches:
        return (tr("category_patches"), "⚡")
    if "data" in provides or "storage" in provides:
        return (tr("category_data"), "📦")
    return (tr("category_extension"), "🧩")


class ModsDialog(QDialog):
    """Dialog for viewing, enabling, disabling, and inspecting installed mods."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(tr("mods_manager_title"))
        self.setMinimumSize(850, 580)
        self.resize(1160, 680)

        # State
        self._cfg = load_config()
        self._installed_mods: list[tuple[ModManifest, Path]] = []
        self._exclusive_conflicts: list[tuple[str, list[str]]] = []
        self._current_manifest: ModManifest | None = None
        self._current_path: Path | None = None

        self._setup_ui()
        self._load_mods()

    def _setup_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(12)

        # Header area: Title & Search bar
        header_layout = QHBoxLayout()
        header_layout.addWidget(look(QLabel(tr("mods_group_title")), "title"))
        header_layout.addStretch()
        self._search_input = QLineEdit()
        self._search_input.setPlaceholderText(tr("mods_search_placeholder"))
        self._search_input.setClearButtonEnabled(True)
        self._search_input.setFixedWidth(300)
        self._search_input.textChanged.connect(self._apply_filter)
        # Filter buttons bar (All / Enabled / Disabled)
        filter_bar = QHBoxLayout()
        filter_bar.setSpacing(8)

        self._btn_filter_all = look(QPushButton(tr("mods_filter_all", count=0)), "quiet")
        self._btn_filter_all.setCheckable(True)
        self._btn_filter_all.setChecked(True)
        self._btn_filter_all.clicked.connect(lambda: self._set_filter_mode("all"))
        filter_bar.addWidget(self._btn_filter_all)

        self._btn_filter_enabled = look(QPushButton(tr("mods_filter_enabled", count=0)), "quiet")
        self._btn_filter_enabled.setCheckable(True)
        self._btn_filter_enabled.clicked.connect(lambda: self._set_filter_mode("enabled"))
        filter_bar.addWidget(self._btn_filter_enabled)

        self._btn_filter_disabled = look(QPushButton(tr("mods_filter_disabled", count=0)), "quiet")
        self._btn_filter_disabled.setCheckable(True)
        self._btn_filter_disabled.clicked.connect(lambda: self._set_filter_mode("disabled"))
        filter_bar.addWidget(self._btn_filter_disabled)

        self._create_btn = QPushButton(tr("mod_creator_button"))
        self._create_btn.clicked.connect(self._open_mod_creator)
        header_layout.addWidget(self._create_btn)
        self._stores_btn = QPushButton(tr("stores_button"))
        self._stores_btn.clicked.connect(self._open_stores)
        header_layout.addWidget(self._stores_btn)
        self._install_btn = QPushButton(tr("mods_install_file"))
        self._install_btn.clicked.connect(self._install_file)
        header_layout.addWidget(self._install_btn)
        layout.addLayout(header_layout)
        filter_bar.addStretch()
        filter_bar.addWidget(self._search_input)
        layout.addLayout(filter_bar)
        self._filter_mode = "all"

        # Safe mode banner (shown only in --safe-mode)
        self._safe_mode_banner = QLabel(f"🛡️ {tr('mods_safe_mode_banner')}")
        self._safe_mode_banner.setWordWrap(True)
        self._safe_mode_banner.setStyleSheet(
            "background: #3b2e1e; color: #f9e2af; padding: 8px 12px; border-radius: 6px; font-weight: bold;"
        )
        self._safe_mode_banner.setVisible(is_safe_mode())
        layout.addWidget(self._safe_mode_banner)

        # Exclusive slot conflicts banner (DOC §8 — shown only when conflicts exist)
        self._conflicts_banner = QLabel()
        self._conflicts_banner.setWordWrap(True)
        self._conflicts_banner.setTextFormat(Qt.RichText)
        self._conflicts_banner.setStyleSheet(
            "background: #3d2c2e; color: #fab387; padding: 8px 12px; border-radius: 6px;"
        )
        self._conflicts_banner.hide()
        layout.addWidget(self._conflicts_banner)

        # Splitter: Left = Mods List, Right = Details Panel
        splitter = QSplitter(Qt.Horizontal)

        # Left: List of mods + Priority controls (DOC §8)
        left_widget = look(QFrame(), "card")
        left_layout = QVBoxLayout(left_widget)
        left_layout.setContentsMargins(10, 10, 10, 10)
        left_layout.setSpacing(6)

        self._mod_list = QListWidget()
        self._mod_list.setSelectionMode(QListWidget.SingleSelection)
        self._mod_list.currentItemChanged.connect(self._on_mod_selected)
        self._mod_list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self._mod_list.setVerticalScrollMode(QListWidget.ScrollPerPixel)
        look(self._mod_list, "rows")
        rows = ModRow(self._mod_list)
        rows.switched.connect(self._switch_row)
        self._mod_list.setItemDelegate(rows)
        left_layout.addWidget(self._mod_list, 1)
        self._technical_btn = look(QPushButton(), "link")
        self._technical_btn.setCheckable(True)
        self._technical_btn.toggled.connect(self._apply_filter)
        left_layout.addWidget(self._technical_btn, 0, Qt.AlignLeft)

        self._order_bar = order_bar = QHBoxLayout()
        order_bar.setSpacing(6)
        order_lbl = QLabel(f"{tr('mods_priority_label')}:")
        look(order_lbl, "muted")
        order_lbl.setToolTip(tr("mods_priority_hint"))
        order_bar.addWidget(order_lbl)

        self._btn_move_up = QPushButton(f"▲ {tr('mods_priority_up')}")
        self._btn_move_up.setToolTip(tr("mods_priority_hint"))
        self._btn_move_up.clicked.connect(lambda: self._move_selected_mod(-1))
        order_bar.addWidget(self._btn_move_up)

        self._btn_move_down = QPushButton(f"▼ {tr('mods_priority_down')}")
        self._btn_move_down.setToolTip(tr("mods_priority_hint"))
        self._btn_move_down.clicked.connect(lambda: self._move_selected_mod(1))
        order_bar.addWidget(self._btn_move_down)

        self._btn_reset_order = look(QPushButton(tr("mods_priority_reset")), "link")
        self._btn_reset_order.clicked.connect(self._reset_mod_order)
        order_bar.addStretch()

        splitter.addWidget(left_widget)
        splitter.setStretchFactor(0, 6)

        # Right: Detail scroll area
        self._scroll_area = QScrollArea()
        self._scroll_area.setWidgetResizable(True)
        self._scroll_area.setFrameShape(QFrame.NoFrame)
        self._scroll_area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)

        self._detail_container = look(QFrame(), "card")
        self._detail_layout = QVBoxLayout(self._detail_container)
        self._detail_layout.setContentsMargins(18, 16, 18, 16)
        self._detail_layout.setSpacing(14)

        self._setup_detail_view()
        self._scroll_area.setWidget(self._detail_container)

        splitter.addWidget(self._scroll_area)
        splitter.setStretchFactor(1, 4)
        splitter.setHandleWidth(12)
        splitter.setSizes([680, 440])

        layout.addWidget(splitter, 1)

        # Bottom Bar: Summary, open folder button, close button
        bottom_layout = QHBoxLayout()
        open_folder_btn = look(QPushButton(tr("mods_open_folder")), "link")
        open_folder_btn.clicked.connect(self._open_mods_folder)
        bottom_layout.addWidget(open_folder_btn)
        bottom_layout.addStretch()

        btn_box = QDialogButtonBox(QDialogButtonBox.Close)
        btn_box.rejected.connect(self.accept)
        bottom_layout.addWidget(btn_box)

        layout.addLayout(bottom_layout)
        from .help_bridge import mark
        for widget, name in ((self._mod_list, "list"), (self._install_btn, "install"), (self._stores_btn, "stores"), (open_folder_btn, "folder")):
            mark(widget, f"mods.{name}")

    def _setup_detail_view(self) -> None:
        """Create widgets inside the right-hand detail pane."""
        # Empty placeholder
        self._empty_label = QLabel(tr("mods_select_hint"))
        self._empty_label.setAlignment(Qt.AlignCenter)
        look(self._empty_label, "muted").setWordWrap(True)
        self._detail_layout.addWidget(self._empty_label)

        # Content widget
        self._content_widget = QWidget()
        content_layout = QVBoxLayout(self._content_widget)
        content_layout.setContentsMargins(0, 0, 0, 0)
        content_layout.setSpacing(12)

        self._title_lbl = look(QLabel(), "name")
        self._title_lbl.setWordWrap(True)
        content_layout.addWidget(self._title_lbl)
        self._badge_status = look(QLabel(), "muted")
        self._badge_status.setWordWrap(True)
        content_layout.addWidget(self._badge_status)
        self._desc_lbl = QLabel()
        self._desc_lbl.setTextFormat(Qt.PlainText)
        self._desc_lbl.setWordWrap(True)
        content_layout.addWidget(self._desc_lbl)
        self._notice_lbl = look(QLabel(), "note")
        self._notice_lbl.setWordWrap(True)
        self._notice_lbl.hide()
        content_layout.addWidget(self._notice_lbl)
        self._toggle_btn = look(QPushButton(), "primary")
        self._toggle_btn.clicked.connect(self._toggle_current_mod)
        content_layout.addWidget(self._toggle_btn)
        from .help_bridge import mark
        self._change_btn = mark(QPushButton(tr("mod_change_button")), "mods.change")
        self._change_btn.clicked.connect(self._change_current_mod)
        content_layout.addWidget(self._change_btn)
        self._remove_btn = look(QPushButton(tr("mods_remove")), "danger")
        self._remove_btn.clicked.connect(self._remove_current_mod)
        content_layout.addWidget(self._remove_btn)

        # What a mod author or a troubleshooter needs, folded for everyone else.
        details = AdvancedSection(title_key="mods_details")
        tech = QWidget()
        tech_layout = QVBoxLayout(tech)
        tech_layout.setContentsMargins(0, 0, 0, 0)
        details.form.addRow(tech)

        details.content.setMinimumWidth(0)
        self._badge_id = QLabel()
        self._badge_id.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self._badge_id.setWordWrap(True)
        tech_layout.addWidget(self._badge_id)
        tech_layout.addLayout(self._order_bar)
        tech_layout.addWidget(self._btn_reset_order, 0, Qt.AlignLeft)

        # "What This Mod Modifies" (Ce que ce mod modifie)
        self._changes_lbl = QLabel()
        self._changes_lbl.setWordWrap(True)
        self._changes_lbl.setTextFormat(Qt.RichText)
        tech_layout.addWidget(self._changes_lbl)

        # Location and author metadata box
        self._meta_lbl = look(QLabel(), "muted")
        self._meta_lbl.setWordWrap(True)
        tech_layout.addWidget(self._meta_lbl)
        content_layout.addWidget(details)

        content_layout.addStretch()
        self._detail_layout.addWidget(self._content_widget)
        self._content_widget.hide()

    def _ordered_installed_mods(self) -> list[tuple[ModManifest, Path]]:
        """Return installed mods ordered by user priority (DOC §8), then alphabetically."""
        user_order = get_user_mod_order(self._cfg)
        rank = {mid: idx for idx, mid in enumerate(user_order)}
        fallback = len(rank)
        return sorted(
            self._installed_mods,
            key=lambda pair: (rank.get(pair[0].id, fallback), pair[0].id),
        )

    def _group_at(self, row: int) -> str:
        item = self._mod_list.item(row)
        return mod_group(*item.data(Qt.UserRole)) if item is not None and not item.isHidden() else ""

    def _neighbour(self, delta: int) -> int:
        """The row to swap with: the next one of the same group, -1 when there is none."""
        row = self._mod_list.currentRow()
        return row + delta if row >= 0 and self._group_at(row) == self._group_at(row + delta) else -1

    def _load_mods(self) -> None:
        """Scan disk and populate the list widget."""
        self._installed_mods = discover_installed_mods()
        self._apply_filter()

    def _update_conflicts_banner(self) -> None:
        from html import escape

        from axiom.kernel.loader import unreadable_mods

        lines = ["⚠️ " + escape(tr("mods_unreadable", folder=folder, reason=reason)) for folder, reason in unreadable_mods()]
        parts = []
        for slot_name, mods_in_order in self._exclusive_conflicts:
            winner = mods_in_order[0]
            others = ", ".join(mods_in_order[1:])
            parts.append(
                f"<code>{slot_name}</code> → "
                + tr("mods_conflicts_winner", winner=f"<b>{winner}</b>", others=others)
            )
        if parts:
            lines.append(f"⚠️ <b>{tr('mods_conflicts_title')} :</b> " + " &nbsp;|&nbsp; ".join(parts))
        self._conflicts_banner.setText("<br>".join(lines))
        self._conflicts_banner.setVisible(bool(lines))

    def _update_priority_buttons(self) -> None:
        self._btn_move_up.setEnabled(self._neighbour(-1) >= 0)
        self._btn_move_down.setEnabled(self._neighbour(1) >= 0)
        self._btn_reset_order.setEnabled(bool(get_user_mod_order(self._cfg)))

    def _move_selected_mod(self, delta: int) -> None:
        """Move the currently selected mod up (-1) or down (+1) in user load priority."""
        row = self._mod_list.currentRow()
        target_row = self._neighbour(delta)
        if row < 0 or target_row < 0:
            return
        cur_item = self._mod_list.item(row)
        nbr_item = self._mod_list.item(target_row)
        if cur_item is None or nbr_item is None:
            return
        cur_id = cur_item.data(Qt.UserRole)[0].id
        nbr_id = nbr_item.data(Qt.UserRole)[0].id

        ordered_ids = [m.id for m, _p in self._ordered_installed_mods()]
        i_cur = ordered_ids.index(cur_id)
        i_nbr = ordered_ids.index(nbr_id)
        ordered_ids[i_cur], ordered_ids[i_nbr] = ordered_ids[i_nbr], ordered_ids[i_cur]

        set_user_mod_order(self._cfg, ordered_ids)
        save_config(self._cfg)
        self._apply_filter()

    def _reset_mod_order(self) -> None:
        """Clear custom user mod priority order back to alphabetical default."""
        set_user_mod_order(self._cfg, [])
        save_config(self._cfg)
        self._apply_filter()

    def _apply_filter(self) -> None:
        """Fill the list: group by group, what the search and the state ask for."""
        query = self._search_input.text().strip().lower()
        selected_id = self._current_manifest.id if self._current_manifest else None

        self._mod_list.clear()

        ordered_mods = self._ordered_installed_mods()
        total = len(ordered_mods)
        enabled_count = 0
        disabled_count = 0

        item_to_reselect: QListWidgetItem | None = None
        from axiom.kernel.loader import plan_modpack
        plan = plan_modpack(installed=ordered_mods, config=self._cfg)
        planned_statuses = plan.statuses
        self._exclusive_conflicts = list(plan.exclusive_conflicts)
        self._update_conflicts_banner()
        self._safe_mode_banner.setVisible(is_safe_mode())

        has_custom_order = bool(get_user_mod_order(self._cfg))

        places = {manifest.id: n for n, (manifest, _path) in enumerate(ordered_mods, start=1)}
        ordered_mods.sort(key=lambda pair: GROUPS.index(mod_group(*pair)))  # stable: the order stays inside a group
        # Folded unless asked for, searched for, or the one selected (just switched, just installed).
        unfolded = self._technical_btn.isChecked() or bool(query)
        technical = 0
        shown_group = ""
        for manifest, path in ordered_mods:
            enabled = (
                is_mod_enabled_in_config(manifest.id, self._cfg, manifest)
                if is_safe_mode()
                else is_mod_enabled(manifest.id, self._cfg, manifest)
            )
            active = is_mod_active(manifest.id)
            state, _reason = self._status_for(
                manifest.id, enabled, active, planned_statuses=planned_statuses
            )
            effectively_on = state in ("active", "next_launch_on")
            if effectively_on:
                enabled_count += 1
            else:
                disabled_count += 1

            cat_label, cat_icon = categorize_mod(manifest)

            mod_title = manifest.localized_name()
            mod_desc = manifest.localized_description()

            # Match search query
            matches_query = (
                not query
                or query in manifest.id.lower()
                or query in mod_title.lower()
                or query in mod_desc.lower()
                or query in cat_label.lower()
            )
            if not matches_query:
                continue

            # Match filter mode
            if self._filter_mode == "enabled" and not effectively_on:
                continue
            if self._filter_mode == "disabled" and effectively_on:
                continue

            group = mod_group(manifest, path)
            item = QListWidgetItem(mod_title)
            item.setData(Qt.UserRole, (manifest, path))
            item.setData(ON, effectively_on)
            item.setData(ABOUT, mod_desc.strip().split("\n")[0])
            side = {"next_launch_on": tr("mods_next_launch"), "next_launch_off": tr("mods_next_launch"),
                    "not_loaded": tr("mods_status_not_loaded")}.get(state, "")
            if not side and has_custom_order:
                side = f"#{places[manifest.id]}"
            item.setData(SIDE, side)
            state_word = tr("mods_status_enabled" if effectively_on else "mods_status_disabled")
            item.setData(Qt.AccessibleTextRole, f"{mod_title}, {state_word}")
            item.setToolTip(mod_desc)
            self._mod_list.addItem(item)
            if group == "technical":
                technical += 1
                item.setHidden(not unfolded and manifest.id != selected_id)
            if group != shown_group and not item.isHidden():
                shown_group = group
                item.setData(HEADING, tr(f"mods_group_{group}"))
            if selected_id and manifest.id == selected_id:
                item_to_reselect = item

        arrow = "▾" if unfolded else "▸"
        self._technical_btn.setText(f"{arrow} {tr('mods_group_technical')} ({technical})")
        self._technical_btn.setVisible(technical > 0 and not query)

        # Update filter button counts
        self._btn_filter_all.setText(tr("mods_filter_all", count=total))
        self._btn_filter_enabled.setText(tr("mods_filter_enabled", count=enabled_count))
        self._btn_filter_disabled.setText(tr("mods_filter_disabled", count=disabled_count))

        if item_to_reselect:
            self._mod_list.setCurrentItem(item_to_reselect)
        elif self._mod_list.count() > 0:
            self._mod_list.setCurrentRow(0)
        else:
            self._empty_label.show()
            self._content_widget.hide()
        self._update_priority_buttons()
        self._create_btn.setVisible(self._mod_creator() is not None)

    def _mod_creator(self) -> Any:
        """The service of `axiom.mod_creator`, None when that mod is off."""
        from axiom.kernel.registry import get_active_registry
        registry = get_active_registry()
        return registry.get_service("mod_creator") if registry is not None else None

    def _turn_running(self) -> bool:
        worker = getattr(getattr(self.parent(), "_tabletop_view", None), "_narrative_worker", None)
        return worker is not None and hasattr(worker, "isRunning") and worker.isRunning()

    def _reload(self, selected: str | None) -> None:
        self._cfg = load_config()
        self._refresh_parent()
        self._installed_mods = discover_installed_mods()
        self._current_manifest = next((m for m, _p in self._installed_mods if m.id == selected), None)
        self._apply_filter()

    @Slot()
    def _open_stores(self) -> None:
        from .stores_dialog import StoresDialog
        dialog = StoresDialog(self, self._turn_running)
        dialog.exec()
        if dialog.installed:
            self._reload(dialog.installed[-1])

    @Slot()
    def _install_file(self) -> None:
        """A mod received as a file: checked, installed, started."""
        if self._turn_running():
            QMessageBox.warning(self, tr("mods_manager_title"), tr("mods_turn_running"))
            return
        path, _kind = QFileDialog.getOpenFileName(self, tr("mods_install_file"), "", "Mod (*.axmod *.zip)")
        if not path or QMessageBox.question(
            self, tr("mods_manager_title"), tr("mods_install_q", name=Path(path).name)
        ) != QMessageBox.Yes:
            return
        from axiom.kernel.store import StoreError, install_and_start
        from axiom.mod_data import check_mod
        try:
            manifest, outcome, reason = install_and_start(path, check_mod)
        except StoreError as err:
            QMessageBox.warning(self, tr("mods_manager_title"), str(err))
            return
        self._reload(manifest.id)
        if outcome == "failed":
            QMessageBox.warning(self, tr("mods_manager_title"), tr("mods_enable_failed", mod_id=manifest.id, reason=reason))
        elif outcome == "next_launch":
            QMessageBox.information(self, tr("mods_manager_title"), tr("mods_enable_next_launch_notice"))

    @Slot()
    def _remove_current_mod(self) -> None:
        manifest = self._current_manifest
        if manifest is None:
            return
        if self._turn_running():
            QMessageBox.warning(self, tr("mods_manager_title"), tr("mods_turn_running"))
            return
        if QMessageBox.question(self, tr("mods_manager_title"), tr("mods_remove_q", name=manifest.name)) != QMessageBox.Yes:
            return
        from axiom.kernel.store import StoreError, uninstall_mod
        try:
            uninstall_mod(manifest.id)
        except StoreError as err:
            QMessageBox.warning(self, tr("mods_manager_title"), str(err))
            return
        disable_mod_hot(manifest.id)
        self._reload(None)

    @Slot()
    def _change_current_mod(self) -> None:
        if self._current_manifest is not None:
            self._open_mod_creator(change=(self._current_manifest.id, self._current_manifest.localized_name()))

    def _open_mod_creator(self, _checked: bool = False, change: tuple[str, str] | None = None) -> None:
        from .mod_creator_dialog import ModCreatorDialog
        dialog = ModCreatorDialog(self._mod_creator(), self, self._turn_running, change)
        dialog.exec()
        if dialog.installed_id is None:
            return
        self._cfg = load_config()  # written by the installation
        self._refresh_parent()
        self._installed_mods = discover_installed_mods()
        self._current_manifest = next(
            (m for m, _p in self._installed_mods if m.id == dialog.installed_id), self._current_manifest
        )
        self._apply_filter()

    def _refresh_parent(self) -> None:
        """The other views show or hide what depends on the active mods."""
        parent = self.parent()
        if parent is not None:
            if hasattr(parent, "_tabletop_view") and hasattr(parent._tabletop_view, "update_mod_visibility"):
                parent._tabletop_view.update_mod_visibility(self._cfg)
            if hasattr(parent, "_hub_view") and hasattr(parent._hub_view, "update_mod_visibility"):
                parent._hub_view.update_mod_visibility(self._cfg)
            if hasattr(parent, "update_mod_visibility"):
                parent.update_mod_visibility(self._cfg)

    def _set_filter_mode(self, mode: str) -> None:
        self._filter_mode = mode
        self._btn_filter_all.setChecked(mode == "all")
        self._btn_filter_enabled.setChecked(mode == "enabled")
        self._btn_filter_disabled.setChecked(mode == "disabled")
        self._apply_filter()

    @Slot(QModelIndex)
    def _switch_row(self, index: QModelIndex) -> None:
        self._mod_list.setCurrentRow(index.row())
        self._toggle_current_mod()

    @Slot(QListWidgetItem, QListWidgetItem)
    def _on_mod_selected(self, current: QListWidgetItem | None, previous: QListWidgetItem | None) -> None:
        if not current:
            self._current_manifest = None
            self._current_path = None
            self._empty_label.show()
            self._content_widget.hide()
            return

        manifest, path = current.data(Qt.UserRole)
        self._current_manifest = manifest
        self._current_path = path

        self._empty_label.hide()
        self._content_widget.show()
        self._render_mod_details(manifest, path)
        self._update_priority_buttons()

    def _status_for(
        self,
        mod_id: str,
        enabled: bool,
        active: bool,
        planned_statuses: dict[str, Any] | None = None,
    ) -> tuple[str, str]:
        """Displayed state and reason: the real status of this process, and for a change
        not applied yet, the plan of the next launch (D13: never "enabled" for a mod
        that will not load)."""
        from axiom.kernel.loader import (
            STATE_ACTIVE,
            STATE_DISABLED,
            STATE_ENABLED,
            STATE_NEXT_LAUNCH,
            get_mod_status,
            plan_modpack,
        )

        current = get_mod_status(mod_id)
        if current is not None and current.state == STATE_NEXT_LAUNCH:
            return "next_launch_off", current.reason
        if active or (current is not None and current.state == STATE_ACTIVE):
            return "active", current.reason if current else ""
        if not enabled:
            return "disabled", ""
        # Enabled but not running: will it load at next launch, and if not, why?
        if current is not None and current.state not in (STATE_DISABLED, STATE_ENABLED, STATE_ACTIVE):
            return "not_loaded", current.reason
        if planned_statuses is None:
            planned_statuses = plan_modpack(config=self._cfg).statuses
        planned = planned_statuses.get(mod_id)
        if planned is not None and planned.state != STATE_ENABLED:
            return "not_loaded", planned.reason
        return "next_launch_on", ""

    def _render_mod_details(self, manifest: ModManifest, path: Path) -> None:
        enabled = (
            is_mod_enabled_in_config(manifest.id, self._cfg, manifest)
            if is_safe_mode()
            else is_mod_enabled(manifest.id, self._cfg, manifest)
        )
        active = is_mod_active(manifest.id)
        cat_label, cat_icon = categorize_mod(manifest)
        mod_title = manifest.localized_name()
        mod_desc = manifest.localized_description()

        # Title
        self._title_lbl.setText(mod_title)

        state, reason = self._status_for(manifest.id, enabled, active)
        currently_on = enabled if is_safe_mode() else (
            state != "next_launch_off" and (enabled or state == "active")
        )

        from axiom.kernel.store import is_removable
        self._remove_btn.setVisible(is_removable(path))
        creator = self._mod_creator()
        self._change_btn.setVisible(creator is not None and creator.can_change(manifest.id, path))

        # Toggle button
        if currently_on:
            self._toggle_btn.setText(tr("mods_btn_disable"))
        else:
            self._toggle_btn.setText(tr("mods_btn_enable"))
        look(self._toggle_btn, "" if currently_on else "primary")

        # Badges
        self._badge_id.setText(f"ID: {manifest.id}")
        if state == "active":
            text, notice = f"● {tr('mods_status_enabled')}", ""
        elif state == "next_launch_on":
            text = f"● {tr('mods_status_enabled')} ({tr('mods_next_launch')})"
            notice = f"{tr('mods_enable_restart_notice')}"
        elif state == "next_launch_off":
            text = f"○ {tr('mods_status_disabled')} ({tr('mods_next_launch')})"
            notice = f"{tr('mods_restart_required_notice')}"
        elif state == "not_loaded":
            text = f"✕ {tr('mods_status_not_loaded')}"
            notice = f"{tr('mods_not_loaded_notice', reason=reason)}"
        else:
            text, notice = f"○ {tr('mods_status_disabled')}", ""
        origin = manifest.author if is_removable(path) and manifest.author else ""
        if not is_removable(path):
            origin = tr("mods_shipped")
        self._badge_status.setText(" · ".join(x for x in (text, tr("version_fmt", version=manifest.version), origin) if x))
        self._notice_lbl.setText(notice)
        self._notice_lbl.setVisible(bool(notice))

        # Description
        desc_text = mod_desc.strip() if mod_desc else tr("mods_no_description")
        self._desc_lbl.setText(desc_text)

        # What This Mod Modifies (Detailed breakdown)
        changes_html: list[str] = []

        # 1. Catégorie & Provides
        provides_str = ", ".join(manifest.ordering.provides) if manifest.ordering.provides else "—"
        changes_html.append(f"<b>{tr('mods_meta_category')} :</b> {cat_icon} {cat_label}")
        changes_html.append(f"<b>{tr('mods_meta_provides')} :</b> <code>{provides_str}</code>")

        # 2. Hooks
        if manifest.contributes.hooks:
            hooks_formatted = "<br>&nbsp;&nbsp;• ".join(f"<code>{h}</code>" for h in manifest.contributes.hooks)
            changes_html.append(f"<b>{tr('mods_meta_hooks_subscribed')} :</b><br>&nbsp;&nbsp;• {hooks_formatted}")
        else:
            changes_html.append(f"<b>{tr('mods_meta_hooks')} :</b> <i>{tr('mods_meta_none')}</i>")

        # 3. Slots
        if manifest.contributes.slots:
            slots_formatted = "<br>&nbsp;&nbsp;• ".join(f"<code>{s}</code>" for s in manifest.contributes.slots)
            changes_html.append(f"<b>{tr('mods_meta_slots_contributed')} :</b><br>&nbsp;&nbsp;• {slots_formatted}")
        else:
            changes_html.append(f"<b>{tr('mods_meta_slots')} :</b> <i>{tr('mods_meta_none')}</i>")

        # 4. Patches
        if manifest.contributes.patches:
            patches_formatted = "<br>&nbsp;&nbsp;• ".join(f"<code>{p}</code>" for p in manifest.contributes.patches)
            changes_html.append(f"<b>{tr('mods_meta_patches')} :</b><br>&nbsp;&nbsp;• {patches_formatted}")

        # 5. Slots ouverts créés par ce mod
        if manifest.provides_slots:
            slots_list = "<br>&nbsp;&nbsp;• ".join(f"<code>{s}</code>" for s in manifest.provides_slots.keys())
            changes_html.append(f"<b>{tr('mods_meta_slots_provided')} :</b><br>&nbsp;&nbsp;• {slots_list}")

        # 6. Dépendances
        if manifest.dependencies:
            deps_formatted = ", ".join(f"<code>{d}</code>" for d in manifest.dependencies.keys())
            changes_html.append(f"<b>{tr('mods_meta_dependencies')} :</b> {deps_formatted}")

        if manifest.python_requires:
            py_formatted = ", ".join(f"<code>{p}</code>" for p in manifest.python_requires)
            changes_html.append(f"<b>{tr('mods_meta_python_deps')} :</b> {py_formatted}")

        # 7. Exclusive slot conflicts involving this mod (DOC §8)
        mod_conflict_lines = []
        for slot_name, contenders in self._exclusive_conflicts:
            if manifest.id not in contenders:
                continue
            winner = contenders[0]
            if winner == manifest.id:
                others = ", ".join(f"<code>{m}</code>" for m in contenders[1:])
                mod_conflict_lines.append(
                    "🏆 " + tr("mods_conflict_slot_winner", slot=f"<code>{slot_name}</code>", others=others)
                )
            else:
                mod_conflict_lines.append(
                    "⚠️ " + tr("mods_conflict_slot_overridden", slot=f"<code>{slot_name}</code>", winner=f"<code>{winner}</code>")
                )
        if mod_conflict_lines:
            changes_html.append(
                f"<b>{tr('mods_conflicts_title')} :</b><br>&nbsp;&nbsp;"
                + "<br>&nbsp;&nbsp;".join(mod_conflict_lines)
            )

        self._changes_lbl.setText("<br><br>".join(changes_html))

        # Location metadata
        is_archive = path.is_file() and path.suffix == ".axmod"
        type_str = tr("mods_type_archive") if is_archive else tr("mods_type_directory")
        author_str = manifest.author or tr("mods_author_unknown")
        compat_str = f"v{manifest.axiom_api} ({tr('mods_api_compatible')})" if manifest.axiom_api == 1 else f"v{manifest.axiom_api}"
        self._meta_lbl.setText(
            f"<b>{tr('mods_meta_type')} :</b> {type_str}<br>"
            f"<b>{tr('mods_meta_location')} :</b> <code>{path}</code><br>"
            f"<b>{tr('mods_meta_author')} :</b> {author_str}<br>"
            f"<b>{tr('mods_meta_api_compat')} :</b> {compat_str}<br>"
            f"<i>{tr('mods_restart_hint')}</i>"
        )

    @Slot()
    def _toggle_current_mod(self) -> None:
        """Toggle enabled/disabled state of the selected mod."""
        if not self._current_manifest:
            return
        # Guard against hot-toggling mods while a narrative turn is in progress.
        if self._turn_running():
            QMessageBox.warning(
                self,
                tr("mods_manager_title"),
                tr("mods_turn_running"),
            )
            return

        mod_id = self._current_manifest.id
        current_enabled = (
            is_mod_enabled_in_config(mod_id, self._cfg, self._current_manifest)
            if is_safe_mode()
            else is_mod_enabled(mod_id, self._cfg, self._current_manifest)
        )
        current_state, _ = self._status_for(mod_id, current_enabled, is_mod_active(mod_id))
        currently_on = current_enabled if is_safe_mode() else (
            current_state != "next_launch_off" and (current_enabled or current_state == "active")
        )
        new_state = not currently_on

        if mod_id == "axiom.ui.qt" and not new_state:
            reply = QMessageBox.question(
                self,
                tr("mods_disable_active_ui_title"),
                tr(
                    "mods_disable_active_ui_prompt",
                    mod_name=self._current_manifest.name,
                    mod_id=mod_id,
                ),
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            if reply != QMessageBox.Yes:
                return

            set_mod_enabled(self._cfg, mod_id, False)
            save_config(self._cfg)
            from PySide6.QtWidgets import QApplication

            app = QApplication.instance()
            if app is not None:
                app.quit()
            else:
                self.close()
            return

        set_mod_enabled(self._cfg, mod_id, new_state)
        save_config(self._cfg)

        if new_state:
            from axiom.kernel.loader import enable_mod_hot, get_mod_status
            outcome = enable_mod_hot(mod_id, config=self._cfg)
            if outcome == "failed":
                reason = getattr(get_mod_status(mod_id), "reason", "") or outcome
                QMessageBox.warning(
                    self, tr("mods_manager_title"), tr("mods_enable_failed", mod_id=mod_id, reason=reason)
                )
            elif outcome == "next_launch":
                QMessageBox.information(
                    self,
                    tr("mods_manager_title"),
                    tr("mods_enable_next_launch_notice"),
                )
        else:
            from axiom.kernel.loader import active_mods, stopped_with
            before = active_mods()
            outcome = disable_mod_hot(mod_id)
            dependents = stopped_with(mod_id, before)
            if outcome == "next_launch":
                QMessageBox.information(
                    self,
                    tr("mods_manager_title"),
                    tr("mods_restart_required_notice"),
                )
            elif dependents:
                # D13 / §1.4: the mods that depend on it go down with it, and we say so.
                QMessageBox.information(
                    self,
                    tr("mods_manager_title"),
                    tr("mods_dependents_disabled", mod_id=mod_id, dependents=", ".join(dependents)),
                )

        self._refresh_parent()

        # Refresh UI
        self._apply_filter()

    @Slot()
    def _open_mods_folder(self) -> None:
        """Open the mods directory in the system file explorer."""
        from axiom.kernel.loader import get_user_mods_dir
        mods_dir = get_user_mods_dir()
        mods_dir.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(mods_dir)))
