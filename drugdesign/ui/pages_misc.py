"""Overview, Settings and About pages."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QCheckBox, QComboBox, QFormLayout, QGroupBox,
                               QHBoxLayout, QLabel, QLineEdit, QMessageBox,
                               QPushButton, QRadioButton, QScrollArea,
                               QVBoxLayout, QWidget)

from .. import __version__
from ..ai_client import (PROVIDER_DEFAULTS, load_settings, save_settings,
                         test_connection)
from ..db import Database
from ..i18n import available_languages, get_language, set_language, tr
from ..resources import user_data_dir
from ..theme import THEMES, apply_theme


class OverviewPage(QWidget):
    def __init__(self, db: Database, parent: QWidget | None = None):
        super().__init__(parent)
        self.db = db
        self._goto = None  # set by main window
        outer = QVBoxLayout(self)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        body = QWidget()
        self.lay = QVBoxLayout(body)
        scroll.setWidget(body)
        outer.addWidget(scroll)

        self.title = QLabel()
        self.title.setProperty("class", "H1")
        self.lay.addWidget(self.title)
        self.intro = QLabel()
        self.intro.setWordWrap(True)
        self.lay.addWidget(self.intro)
        self.counts = QLabel()
        self.counts.setWordWrap(True)
        self.counts.setProperty("class", "Muted")
        self.lay.addWidget(self.counts)
        self.policy = QLabel()
        self.policy.setWordWrap(True)
        self.lay.addWidget(self.policy)
        self.actions = QHBoxLayout()
        self.design_btn = QPushButton()
        self.db_btn = QPushButton()
        self.design_btn.clicked.connect(self._go_design)
        self.db_btn.clicked.connect(self._go_db)
        self.actions.addWidget(self.design_btn)
        self.actions.addWidget(self.db_btn)
        self.actions.addStretch(1)
        self.lay.addLayout(self.actions)
        self.lay.addStretch(1)
        self.retranslate()

    def _go_design(self) -> None:
        if self._goto:
            self._goto(1)

    def _go_db(self) -> None:
        if self._goto:
            self._goto(2)

    def retranslate(self) -> None:
        self.title.setText(tr("overview.title"))
        self.intro.setText(tr("overview.intro"))
        try:
            parts = []
            for table in ("amino_acids", "receptors", "cancers", "linkers",
                          "chelators", "small_molecules"):
                label_key = f"db.table.{table}"
                label = tr(label_key)
                if label == label_key:
                    label = table
                parts.append(f"{label}: {self.db.count(table)}")
            self.counts.setText(" · ".join(parts))
        except Exception:
            self.counts.setText("")
        self.policy.setText(tr("overview.policy"))
        self.design_btn.setText(tr("overview.go_design"))
        self.db_btn.setText(tr("overview.go_db"))


class SettingsPage(QWidget):
    def __init__(self, on_theme=None, on_language=None, parent=None):
        super().__init__(parent)
        self.on_theme = on_theme
        self.on_language = on_language
        outer = QVBoxLayout(self)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        body = QWidget()
        lay = QVBoxLayout(body)
        scroll.setWidget(body)
        outer.addWidget(scroll)

        # appearance
        self.appear_box = QGroupBox()
        al = QFormLayout(self.appear_box)
        self.theme_light = QRadioButton()
        self.theme_dark = QRadioButton()
        self.theme_light.setChecked(True)
        self.lang_combo = QComboBox()
        for code, label in available_languages():
            self.lang_combo.addItem(label, code)
        al.addRow(self.theme_light)
        al.addRow(self.theme_dark)
        al.addRow(QLabel(), self.lang_combo)
        self.theme_light.toggled.connect(self._apply)
        self.lang_combo.currentIndexChanged.connect(self._apply)
        lay.addWidget(self.appear_box)

        # AI
        self.ai_box = QGroupBox()
        afl = QFormLayout(self.ai_box)
        self.ai_enabled = QCheckBox()
        self.ai_provider = QComboBox()
        for p in PROVIDER_DEFAULTS:
            self.ai_provider.addItem(p)
        self.ai_base = QLineEdit()
        self.ai_key = QLineEdit()
        self.ai_key.setEchoMode(QLineEdit.EchoMode.Password)
        self.ai_model = QLineEdit()
        self.ai_test = QPushButton()
        self.ai_save = QPushButton()
        self.ai_status = QLabel("")
        self.ai_enabled.toggled.connect(self._provider_changed)
        self.ai_provider.currentTextChanged.connect(self._provider_defaults)
        self.ai_test.clicked.connect(self._test)
        self.ai_save.clicked.connect(self._save)
        afl.addRow(self.ai_enabled)
        afl.addRow(QLabel(), self.ai_provider)
        afl.addRow(QLabel(), self.ai_base)
        afl.addRow(QLabel(), self.ai_key)
        afl.addRow(QLabel(), self.ai_model)
        afl.addRow(QLabel(), self.ai_test)
        afl.addRow(QLabel(), self.ai_save)
        afl.addRow(QLabel(), self.ai_status)
        lay.addWidget(self.ai_box)

        self.db_path_label = QLabel()
        self.db_path_label.setWordWrap(True)
        lay.addWidget(self.db_path_label)
        lay.addStretch(1)
        self._load_ai()
        self.retranslate()

    # ---------------------------------------------------------- theme/lang
    def _apply(self, *_):
        mode = "dark" if self.theme_dark.isChecked() else "light"
        if self.on_theme:
            self.on_theme(mode)
        code = self.lang_combo.currentData()
        if code and code != get_language():
            set_language(code)
            if self.on_language:
                self.on_language()

    # ---------------------------------------------------------- AI panel
    def _load_ai(self) -> None:
        s = load_settings()
        self.ai_enabled.setChecked(bool(s.get("enabled")))
        idx = self.ai_provider.findText(s.get("provider", "openai"))
        self.ai_provider.setCurrentIndex(max(0, idx))
        self.ai_base.setText(s.get("base_url", ""))
        self.ai_key.setText(s.get("api_key", ""))
        self.ai_model.setText(s.get("model", ""))

    def _provider_changed(self, *_):
        self.ai_provider.setEnabled(self.ai_enabled.isChecked())
        self.ai_base.setEnabled(self.ai_enabled.isChecked())
        self.ai_key.setEnabled(self.ai_enabled.isChecked())
        self.ai_model.setEnabled(self.ai_enabled.isChecked())

    def _provider_defaults(self, name: str) -> None:
        d = PROVIDER_DEFAULTS.get(name, {})
        if not self.ai_base.text().strip():
            self.ai_base.setText(d.get("base_url", ""))
        if not self.ai_model.text().strip():
            self.ai_model.setText(d.get("model", ""))

    def _collect(self) -> dict:
        return {
            "enabled": self.ai_enabled.isChecked(),
            "provider": self.ai_provider.currentText(),
            "base_url": self.ai_base.text().strip(),
            "api_key": self.ai_key.text().strip(),
            "model": self.ai_model.text().strip(),
        }

    def _save(self) -> None:
        save_settings(self._collect())
        self.ai_status.setText(tr("settings.saved"))

    def _test(self) -> None:
        save_settings(self._collect())
        ok, msg = test_connection(self._collect())
        self.ai_status.setText(
            f"{'✓' if ok else '✗'} {msg}")

    # ---------------------------------------------------------- i18n
    def retranslate(self) -> None:
        self.appear_box.setTitle(tr("settings.appearance"))
        self.theme_light.setText(tr("settings.theme_light"))
        self.theme_dark.setText(tr("settings.theme_dark"))
        cur = self.lang_combo.currentData()
        self.lang_combo.clear()
        for code, label in available_languages():
            self.lang_combo.addItem(label, code)
        idx = self.lang_combo.findData(cur or get_language())
        self.lang_combo.setCurrentIndex(max(0, idx))
        self.ai_box.setTitle(tr("settings.ai"))
        self.ai_enabled.setText(tr("settings.ai_enabled"))
        self.ai_provider.setItemText(0, self.ai_provider.itemText(0))
        self.ai_base.setPlaceholderText(tr("settings.ai_base"))
        self.ai_key.setPlaceholderText(tr("settings.ai_key"))
        self.ai_model.setPlaceholderText(tr("settings.ai_model"))
        self.ai_test.setText(tr("settings.ai_test"))
        self.ai_save.setText(tr("settings.save"))
        try:
            self.db_path_label.setText(
                tr("settings.db_path", path=str(Path(user_data_dir()))))
        except Exception:
            self.db_path_label.setText("")

    def refresh(self) -> None:
        self.retranslate()
        self._load_ai()


class AboutPage(QWidget):
    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        self.body = QLabel()
        self.body.setWordWrap(True)
        self.body.setTextFormat(Qt.TextFormat.RichText)
        self.body.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        lay.addWidget(self.body)
        lay.addStretch(1)
        self.retranslate()

    def retranslate(self) -> None:
        self.body.setText(tr("about.body", version=__version__))
