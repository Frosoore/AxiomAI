"""mods/axiom.providers/ui/providers_settings_tabs.py

UI settings tabs for axiom.providers:
- UniversalLLMSettingsTab: local & OpenAI-compatible LLM endpoints
- CloudSettingsTab: cloud LLM providers (Gemini, Claude, Venice, Fireworks, OpenAI, OpenRouter)
"""

from __future__ import annotations

import html
from typing import Any

from PySide6.QtCore import Qt, Slot
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QRadioButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from axiom.config import (
    AppConfig,
    CLOUD_BACKENDS,
    build_llm_from_config,
)
from core.localization import tr

from mods.axiom.ui.qt.ui.widgets.advanced_section import AdvancedSection

try:
    from mods.axiom.help_system.ui.help_system import doc
except ImportError:
    def doc(widget: Any, _: str) -> Any:
        return widget


_CLOUD_PROVIDERS: tuple[tuple[str, str], ...] = (
    ("Google Gemini", "gemini"),
    ("Anthropic Claude", "claude"),
    ("Venice AI", "venice"),
    ("Fireworks AI", "fireworks"),
    ("OpenAI", "openai"),
    ("OpenRouter", "openrouter"),
)

_CLOUD_MODEL_PLACEHOLDERS: dict[str, str] = {
    "gemini": "e.g. gemini-flash-latest",
    "claude": "e.g. claude-opus-5-6",
    "venice": "e.g. deepseek-v4-flash",
    "fireworks": "e.g. accounts/fireworks/models/deepseek-v4p1-flash",
    "openai": "e.g. gpt-5.4-mini",
    "openrouter": "e.g. openrouter/auto",
}


_RUNNING: set[Any] = set()


def _start(worker: Any) -> None:
    """Start a thread that outlives its tab: Qt aborts the program when a running one is destroyed."""
    _RUNNING.add(worker)
    worker.finished.connect(lambda: _RUNNING.discard(worker))
    worker.start()


def _status(ok: bool, msg: str) -> str:
    return f'<span style="color:{"#27ae60" if ok else "#c0392b"};">{html.escape(msg).replace(chr(10), "<br>")}</span>'


# USD per 1M tokens (input, output) — serverless models verified live with a
# 1-token completion on 2026-06-12. /models does not list them all (e.g.
# gpt-oss-20b and deepseek-v4-flash answer but are absent from the listing).
FIREWORKS_MODEL_PRICES: dict[str, tuple[float, float]] = {
    "accounts/fireworks/models/gpt-oss-20b": (0.07, 0.30),
    "accounts/fireworks/models/deepseek-v4-flash": (0.14, 0.28),
    "accounts/fireworks/models/gpt-oss-120b": (0.15, 0.60),
    "accounts/fireworks/models/qwen3p6-plus": (0.50, 3.00),
    "accounts/fireworks/models/kimi-k2p5": (0.60, 3.00),
    "accounts/fireworks/models/kimi-k2p6": (0.95, 4.00),
    "accounts/fireworks/models/glm-5p1": (1.40, 4.40),
    "accounts/fireworks/models/deepseek-v4-pro": (1.74, 3.48),
}


def _fireworks_model_entries(models: list[str]) -> list[tuple[str, str]]:
    """(model id, display label) pairs for the Fireworks model picker.

    The /models listing is incomplete (it omits serverless models like
    gpt-oss-20b that do answer), so it is merged with the price table.
    """
    ids = sorted(set(models) | set(FIREWORKS_MODEL_PRICES))
    entries = []
    for mid in ids:
        prices = FIREWORKS_MODEL_PRICES.get(mid)
        label = (f"{mid}   (${prices[0]:.2f} in / ${prices[1]:.2f} out per 1M)"
                 if prices else mid)
        entries.append((mid, label))
    return entries


class _AiChoice(QRadioButton):
    """"Play with this AI": one per provider tab, only one checked in the dialog.

    None checked: a backend of another mod is in use, saving leaves it alone.
    """

    def __init__(self, key: str) -> None:
        super().__init__(tr(key))
        self._key = key
        self.clicked.connect(self.choose)

    def choose(self) -> None:
        for other in self.window().findChildren(_AiChoice):
            other.setChecked(other is self)

    def retranslate(self) -> None:
        self.setText(tr(self._key))


class UniversalLLMSettingsTab(QWidget):
    """Settings tab for OpenAI-compatible local or custom endpoints."""

    tab_id: str = "universal_llm"
    title_key: str = "tab_llm"
    order: int = -20
    help_ref: str = "settings.tab_llm"
    help_page: int = 0

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._test_worker: Any = None
        self._setup_ui()

    def _setup_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)

        self._in_use = doc(_AiChoice("use_local_ai"), "settings.use_local_ai")
        layout.addWidget(self._in_use)

        univ_form = QFormLayout()
        self._univ_url = doc(QLineEdit(), "settings.base_url")
        self._univ_url.setPlaceholderText("http://localhost:11434/v1")
        self._univ_key = doc(QLineEdit(), "settings.api_key")
        self._univ_key.setEchoMode(QLineEdit.Password)
        self._univ_key.setPlaceholderText(tr("optional_key"))
        self._univ_model = doc(QLineEdit(), "settings.main_model")
        self._univ_model.setPlaceholderText("e.g. llama3.2 or gpt-4")
        self._extraction_model = doc(QLineEdit(), "settings.extraction_model")
        self._extraction_model.setPlaceholderText("e.g. llama3.1:8b")
        self._time_model = doc(QLineEdit(), "settings.time_model")
        self._time_model.setPlaceholderText("e.g. llama3.2:1b")

        self._context_size = doc(QSpinBox(), "settings.context_size")
        self._context_size.setRange(0, 1_048_576)
        self._context_size.setSingleStep(4096)
        self._context_size.setSpecialValueText(tr("context_size_auto"))

        self._default_verbosity_combo = doc(QComboBox(), "settings.default_verbosity")
        for level in ("short", "balanced", "talkative"):
            self._default_verbosity_combo.addItem(tr(level), level)

        self._univ_test_btn = doc(QPushButton(tr("test_connection")), "settings.test_connection")
        self._univ_status = QLabel("")
        self._univ_status.setWordWrap(True)

        self._univ_url_label = QLabel(tr("base_url"))
        self._univ_key_label = QLabel(tr("api_key"))
        self._univ_model_label = QLabel(tr("main_model"))
        self._univ_extraction_label = QLabel(tr("extraction_model"))
        self._univ_time_label = QLabel(tr("time_model"))
        self._context_size_label = QLabel(tr("context_size"))
        self._default_verbosity_label = QLabel(tr("default_verbosity"))

        univ_form.addRow(self._univ_url_label, self._univ_url)
        univ_form.addRow(self._univ_key_label, self._univ_key)
        univ_form.addRow(self._univ_model_label, self._univ_model)
        univ_form.addRow(self._default_verbosity_label, self._default_verbosity_combo)
        self._advanced = AdvancedSection()
        self._advanced.form.addRow(self._univ_extraction_label, self._extraction_model)
        self._advanced.form.addRow(self._univ_time_label, self._time_model)
        self._advanced.form.addRow(self._context_size_label, self._context_size)

        test_row = QHBoxLayout()
        test_row.addWidget(self._univ_test_btn)
        test_row.addWidget(self._univ_status, 1)
        univ_form.addRow(test_row)
        univ_form.addRow(self._advanced)

        layout.addLayout(univ_form)
        layout.addStretch()

        self._univ_test_btn.clicked.connect(self._test_universal)

    def load_from_config(self, config: Any) -> None:
        """Populate fields from AppConfig or dict."""
        self._in_use.setChecked(self.wants_focus(config))
        url = getattr(config, "universal_base_url", None)
        if url is None and isinstance(config, dict):
            url = config.get("universal_base_url", "")
        self._univ_url.setText(str(url or "http://localhost:11434/v1"))

        key = getattr(config, "universal_api_key", None)
        if key is None and isinstance(config, dict):
            key = config.get("universal_api_key", "")
        self._univ_key.setText(str(key or ""))

        model = getattr(config, "universal_model", None)
        if model is None and isinstance(config, dict):
            model = config.get("universal_model", "")
        self._univ_model.setText(str(model or "llama3.2"))

        try:
            from axiom.config import get_default_verbosity
            v = get_default_verbosity(config) if not isinstance(config, dict) else config.get("default_verbosity", "balanced")
        except Exception:
            v = getattr(config, "default_verbosity", "balanced")
        v_idx = self._default_verbosity_combo.findData(v)
        if v_idx >= 0:
            self._default_verbosity_combo.setCurrentIndex(v_idx)

        ext_model = getattr(config, "extraction_model", None)
        if ext_model is None and isinstance(config, dict):
            ext_model = config.get("extraction_model", "")
        self._extraction_model.setText(str(ext_model or "llama3.1:8b"))

        t_model = getattr(config, "time_model", None)
        if t_model is None and isinstance(config, dict):
            t_model = config.get("time_model", "")
        self._time_model.setText(str(t_model or "llama3.2:1b"))

        size = config.get("local_context_size", 0) if isinstance(config, dict) else getattr(config, "local_context_size", 0)
        self._context_size.setValue(int(size or 0))

    def wants_focus(self, config: Any) -> bool:
        return getattr(config, "llm_backend", "") == "universal"

    def collect_config(
        self,
        config: Any = None,
        target_dict: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Read fields into dictionary and optionally update config/target_dict."""
        data = {
            "universal_base_url": self._univ_url.text().strip() or "http://localhost:11434/v1",
            "universal_api_key": self._univ_key.text().strip(),
            "universal_model": self._univ_model.text().strip() or "llama3.2",
            "default_verbosity": self._default_verbosity_combo.currentData() or "balanced",
            "extraction_model": self._extraction_model.text().strip() or "llama3.1:8b",
            "time_model": self._time_model.text().strip() or "llama3.2:1b",
            "local_context_size": self._context_size.value(),
        }
        if self._in_use.isChecked():
            data["llm_backend"] = "universal"
        if target_dict is not None:
            target_dict.update(data)
        if config is not None:
            for k, v in data.items():
                if hasattr(config, k):
                    setattr(config, k, v)
                elif isinstance(config, dict):
                    config[k] = v
        return data

    def retranslate_ui(self) -> None:
        """Update localized text for labels and controls."""
        self._in_use.retranslate()
        self._advanced.retranslate()
        self._univ_url_label.setText(tr("base_url"))
        self._univ_key_label.setText(tr("api_key"))
        self._univ_model_label.setText(tr("main_model"))
        self._default_verbosity_label.setText(tr("default_verbosity"))
        for i in range(self._default_verbosity_combo.count()):
            level = self._default_verbosity_combo.itemData(i)
            if level:
                self._default_verbosity_combo.setItemText(i, tr(level))
        self._univ_extraction_label.setText(tr("extraction_model"))
        self._univ_time_label.setText(tr("time_model"))
        self._context_size_label.setText(tr("context_size"))
        self._context_size.setSpecialValueText(tr("context_size_auto"))
        self._univ_key.setPlaceholderText(tr("optional_key"))
        self._univ_test_btn.setText(tr("test_connection"))

    @Slot()
    def _test_universal(self) -> None:
        self._univ_status.setText(tr("testing"))
        self._univ_test_btn.setEnabled(False)
        from workers.connection_test_worker import ConnectionTestWorker

        data = self.collect_config()
        cfg = AppConfig(
            llm_backend="universal",
            universal_base_url=data["universal_base_url"],
            universal_api_key=data["universal_api_key"],
            universal_model=data["universal_model"],
            local_context_size=data["local_context_size"],
        )
        try:
            llm = build_llm_from_config(cfg)
        except Exception as exc:
            self._univ_status.setText(_status(False, str(exc)))
            self._univ_test_btn.setEnabled(True)
            return

        self._test_worker = ConnectionTestWorker(llm)
        self._test_worker.result_ready.connect(self._on_test_result)
        _start(self._test_worker)

    @Slot(bool, str)
    def _on_test_result(self, ok: bool, msg: str) -> None:
        self._univ_status.setText(_status(ok, msg))
        self._univ_test_btn.setEnabled(True)


class CloudSettingsTab(QWidget):
    """Settings tab for commercial cloud LLM providers."""

    tab_id: str = "cloud_llm"
    title_key: str = "tab_cloud"
    order: int = -10
    help_ref: str = "settings.tab_cloud"
    help_page: int = 1

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._test_worker: Any = None
        self._model_worker: Any = None
        self._cloud_values: dict[str, dict[str, str]] = {
            provider: {"key": "", "model": ""} for _, provider in _CLOUD_PROVIDERS
        }
        self._cloud_current_provider: str | None = None
        self._setup_ui()

    def _setup_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)

        self._in_use = doc(_AiChoice("use_cloud_ai"), "settings.use_cloud_ai")
        layout.addWidget(self._in_use)

        self._cloud_form = QFormLayout()

        self._cloud_provider_combo = doc(QComboBox(), "settings.cloud_provider")
        for label, provider in _CLOUD_PROVIDERS:
            self._cloud_provider_combo.addItem(label, provider)
        self._cloud_provider_label = QLabel(tr("cloud_provider"))

        self._cloud_key = doc(QLineEdit(), "settings.cloud_key")
        self._cloud_key.setEchoMode(QLineEdit.Password)
        self._cloud_model = doc(QLineEdit(), "settings.cloud_model")
        self._browse_models_btn = doc(QPushButton(tr("browse_models")), "settings.browse_models")
        self._cloud_test_btn = doc(QPushButton(tr("test_connection")), "settings.test_connection")
        self._cloud_status = QLabel("")
        self._cloud_status.setWordWrap(True)

        self._cloud_key_label = QLabel(tr("api_key"))
        self._cloud_model_label = QLabel(tr("model_name"))

        self._gemini_fallback = doc(QLineEdit(), "settings.gemini_fallback")
        self._gemini_fallback.setPlaceholderText("e.g. gemini-flash-lite-latest")
        self._gemini_fallback_label = QLabel(tr("gemini_fallback_label"))
        self._llm_rpm_spin = doc(QSpinBox(), "settings.llm_rpm")
        self._llm_rpm_spin.setRange(0, 600)
        self._llm_rpm_spin.setSpecialValueText(tr("rpm_unlimited"))
        self._llm_rpm_label = QLabel(tr("llm_rpm_label"))

        self._cloud_form.addRow(self._cloud_provider_label, self._cloud_provider_combo)
        self._cloud_form.addRow(self._cloud_key_label, self._cloud_key)
        self._key_hint = QLabel(tr("cloud_key_hint"))
        self._key_hint.setWordWrap(True)
        self._key_hint.setStyleSheet("color: #a6adc8; font-size: 11px;")
        self._cloud_form.addRow("", self._key_hint)
        model_row = QHBoxLayout()
        model_row.addWidget(self._cloud_model, stretch=1)
        model_row.addWidget(self._browse_models_btn)
        self._cloud_form.addRow(self._cloud_model_label, model_row)
        self._cloud_form.addRow(self._gemini_fallback_label, self._gemini_fallback)
        self._cloud_form.addRow(self._llm_rpm_label, self._llm_rpm_spin)

        test_row = QHBoxLayout()
        test_row.addWidget(self._cloud_test_btn)
        test_row.addWidget(self._cloud_status, 1)
        self._cloud_form.addRow(test_row)

        layout.addLayout(self._cloud_form)
        layout.addStretch()

        self._sync_cloud_fields()

        self._cloud_provider_combo.currentIndexChanged.connect(self._on_cloud_provider_changed)
        self._cloud_test_btn.clicked.connect(self._test_cloud)
        self._browse_models_btn.clicked.connect(self._browse_models)

    def _stash_cloud_fields(self) -> None:
        provider = self._cloud_current_provider
        if provider:
            self._cloud_values[provider] = {
                "key": self._cloud_key.text().strip(),
                "model": self._cloud_model.text().strip(),
            }

    def _sync_cloud_fields(self) -> None:
        provider = self._cloud_provider_combo.currentData()
        self._cloud_current_provider = provider
        values = self._cloud_values.get(provider, {"key": "", "model": ""})
        self._cloud_key.setText(values["key"])
        self._cloud_model.setText(values["model"])
        if provider == "gemini":
            key_placeholder = tr("gemini_key_placeholder")
        else:
            key_placeholder = tr("api_key").rstrip(" :")
        self._cloud_key.setPlaceholderText(key_placeholder)
        self._cloud_model.setPlaceholderText(_CLOUD_MODEL_PLACEHOLDERS.get(provider, ""))
        is_gemini = provider == "gemini"
        self._cloud_form.setRowVisible(self._gemini_fallback, is_gemini)
        self._cloud_form.setRowVisible(self._llm_rpm_spin, is_gemini)

    def wants_focus(self, config: Any) -> bool:
        return getattr(config, "llm_backend", "") in CLOUD_BACKENDS

    @Slot()
    def _on_cloud_provider_changed(self) -> None:
        self._stash_cloud_fields()
        self._cloud_status.setText("")
        self._sync_cloud_fields()

    def load_from_config(self, config: Any) -> None:
        """Populate fields from AppConfig or dict."""
        self._cloud_values = {
            "gemini": {
                "key": getattr(config, "gemini_api_key", ""),
                "model": getattr(config, "gemini_model", "gemini-flash-latest"),
            },
            "claude": {
                "key": getattr(config, "anthropic_api_key", ""),
                "model": getattr(config, "anthropic_model", "claude-opus-5-6"),
            },
            "venice": {
                "key": getattr(config, "venice_api_key", ""),
                "model": getattr(config, "venice_model", "deepseek-v4-flash"),
            },
            "fireworks": {
                "key": getattr(config, "fireworks_api_key", ""),
                "model": getattr(config, "fireworks_model", "accounts/fireworks/models/deepseek-v4p1-flash"),
            },
            "openai": {
                "key": getattr(config, "openai_api_key", ""),
                "model": getattr(config, "openai_model", "gpt-5.4-mini"),
            },
            "openrouter": {
                "key": getattr(config, "openrouter_api_key", ""),
                "model": getattr(config, "openrouter_model", "openrouter/auto"),
            },
        }
        backend = getattr(config, "llm_backend", "gemini")
        provider = backend if backend in CLOUD_BACKENDS else "gemini"
        self._in_use.setChecked(self.wants_focus(config))
        self._cloud_current_provider = None
        idx = self._cloud_provider_combo.findData(provider)
        if idx >= 0:
            self._cloud_provider_combo.setCurrentIndex(idx)
        self._sync_cloud_fields()

        fallback = getattr(config, "gemini_fallback_model", "")
        self._gemini_fallback.setText(str(fallback or ""))

        rpm = getattr(config, "llm_requests_per_minute", 0)
        self._llm_rpm_spin.setValue(int(rpm or 0))

    def collect_config(
        self,
        config: Any = None,
        target_dict: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Read fields into dictionary and optionally update config/target_dict."""
        self._stash_cloud_fields()
        cloud = self._cloud_values

        data = {
            "gemini_api_key": cloud["gemini"]["key"],
            "gemini_model": cloud["gemini"]["model"] or "gemini-flash-latest",
            "anthropic_api_key": cloud["claude"]["key"],
            "anthropic_model": cloud["claude"]["model"] or "claude-opus-5-6",
            "venice_api_key": cloud["venice"]["key"],
            "venice_model": cloud["venice"]["model"] or "deepseek-v4-flash",
            "fireworks_api_key": cloud["fireworks"]["key"],
            "fireworks_model": cloud["fireworks"]["model"] or "accounts/fireworks/models/deepseek-v4p1-flash",
            "openai_api_key": cloud["openai"]["key"],
            "openai_model": cloud["openai"]["model"] or "gpt-5.4-mini",
            "openrouter_api_key": cloud["openrouter"]["key"],
            "openrouter_model": cloud["openrouter"]["model"] or "openrouter/auto",
            "gemini_fallback_model": self._gemini_fallback.text().strip(),
            "llm_requests_per_minute": self._llm_rpm_spin.value(),
        }
        if self._in_use.isChecked():
            data["llm_backend"] = self._cloud_provider_combo.currentData() or "gemini"
        if target_dict is not None:
            target_dict.update(data)
        if config is not None:
            for k, v in data.items():
                if hasattr(config, k):
                    setattr(config, k, v)
                elif isinstance(config, dict):
                    config[k] = v
        return data

    def retranslate_ui(self) -> None:
        """Update localized text for labels and controls."""
        self._in_use.retranslate()
        self._cloud_provider_label.setText(tr("cloud_provider"))
        self._key_hint.setText(tr("cloud_key_hint"))
        self._cloud_key_label.setText(tr("api_key"))
        self._cloud_model_label.setText(tr("model_name"))
        self._cloud_test_btn.setText(tr("test_connection"))
        self._browse_models_btn.setText(tr("browse_models"))
        self._stash_cloud_fields()
        self._sync_cloud_fields()

    def _draft_config(self) -> AppConfig:
        """The displayed provider's settings."""
        self._stash_cloud_fields()
        provider = self._cloud_provider_combo.currentData()
        values = self._cloud_values[provider]
        prefix = "anthropic" if provider == "claude" else provider
        fields = {"llm_backend": provider, f"{prefix}_api_key": values["key"]}
        if values["model"]:
            fields[f"{prefix}_model"] = values["model"]
        if provider == "gemini":
            fields["gemini_fallback_model"] = self._gemini_fallback.text().strip()
            fields["llm_requests_per_minute"] = self._llm_rpm_spin.value()
        return AppConfig(**fields)

    @Slot()
    def _test_cloud(self) -> None:
        from workers.connection_test_worker import ConnectionTestWorker

        try:
            llm = build_llm_from_config(self._draft_config())
        except Exception as exc:
            self._cloud_status.setText(_status(False, str(exc)))
            return
        self._cloud_status.setText(tr("testing"))
        self._cloud_test_btn.setEnabled(False)
        self._test_worker = ConnectionTestWorker(llm, probe_model=True)
        self._test_worker.result_ready.connect(self._on_test_result)
        _start(self._test_worker)

    @Slot(bool, str)
    def _on_test_result(self, ok: bool, msg: str) -> None:
        self._cloud_status.setText(_status(ok, msg))
        self._cloud_test_btn.setEnabled(True)

    @Slot()
    def _browse_models(self) -> None:
        from workers.model_list_worker import ModelListWorker

        try:
            cfg = self._draft_config()
            llm = build_llm_from_config(cfg)
        except Exception as exc:
            self._cloud_status.setText(_status(False, str(exc)))
            return
        self._listing_provider = cfg.llm_backend
        self._cloud_status.setText(tr("loading_models"))
        self._browse_models_btn.setEnabled(False)
        self._model_worker = ModelListWorker(llm)
        self._model_worker.models_ready.connect(self._on_models_listed)
        _start(self._model_worker)

    @Slot(list)
    def _on_models_listed(self, models: list) -> None:
        self._browse_models_btn.setEnabled(True)
        self._cloud_status.setText("")
        if self._cloud_provider_combo.currentData() != self._listing_provider:
            return  # another provider was picked meanwhile
        if self._listing_provider == "fireworks":
            entries = _fireworks_model_entries(models)
        else:
            entries = [(m, m) for m in sorted(models)]
        if not entries:
            QMessageBox.information(self, tr("browse_models"), tr("no_models_found"))
            return
        chosen = self._pick_model(entries)
        if chosen:
            self._cloud_model.setText(chosen)
            self._stash_cloud_fields()

    def _pick_model(self, entries: list[tuple[str, str]]) -> str | None:
        dlg = QDialog(self)
        dlg.setWindowTitle(tr("select_model"))
        dlg.resize(480, 420)
        layout = QVBoxLayout(dlg)
        search = QLineEdit()
        search.setPlaceholderText(tr("filter_models_placeholder"))
        layout.addWidget(search)
        listing = QListWidget()
        current = self._cloud_model.text().strip()
        for model_id, label in entries:
            item = QListWidgetItem(label)
            item.setData(Qt.UserRole, model_id)
            listing.addItem(item)
            if model_id == current:
                listing.setCurrentItem(item)
        layout.addWidget(listing)

        def _filter(text: str) -> None:
            for i in range(listing.count()):
                listing.item(i).setHidden(text.lower() not in listing.item(i).text().lower())

        search.textChanged.connect(_filter)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(dlg.accept)
        buttons.rejected.connect(dlg.reject)
        layout.addWidget(buttons)
        listing.itemDoubleClicked.connect(lambda _: dlg.accept())
        if dlg.exec() == QDialog.Accepted and listing.currentItem():
            return listing.currentItem().data(Qt.UserRole)
        return None
