"""Main application window: sidebar navigation, theming, i18n and pages."""

from __future__ import annotations

import json
from pathlib import Path

from PySide6.QtCore import Qt, QTimer, QSize
from PySide6.QtGui import QIcon, QPixmap, QFont
from types import SimpleNamespace
from .workers import Tasks, database_job, POOL
from ..resources import database_path, asset_path
from PySide6.QtWidgets import (QApplication, QFrame, QHBoxLayout, QLabel,
                               QMainWindow, QPushButton, QStackedWidget,
                               QVBoxLayout, QWidget)

from ..db import Database
from ..i18n import get_language, set_language, tr
from ..resources import user_data_dir
from ..theme import THEMES, apply_theme
from .page_databases import DatabasePage
from .ai_widgets import TokenBadge
from .page_design import DesignPage
from .pages_misc import AboutPage, OverviewPage, SettingsPage

PREFS_FILE = "ui_prefs.json"
NAV_KEYS = ("nav.overview", "nav.design", "nav.databases", "nav.settings",
            "nav.about")


def _load_prefs() -> dict:
    path = Path(user_data_dir()) / PREFS_FILE
    if path.exists():
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {}


def _save_prefs(prefs: dict) -> None:
    try:
        path = Path(user_data_dir()) / PREFS_FILE
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(prefs, indent=2), encoding="utf-8")
    except Exception:
        pass


class MainWindow(QMainWindow):
    def __init__(self, db_path: str | None = None, parent=None):
        super().__init__(parent)
        self.db = SimpleNamespace(path=Path(db_path) if db_path else database_path())
        self.tasks = Tasks(self)
        self.ready = False
        self.resize(1380, 940)
        self.setWindowTitle('DrugDesign / Loading research workspace')
        self.setWindowIcon(QIcon(str(asset_path('assets','DrugDesign.ico'))))
        loading = QLabel('DrugDesign / Preparing curated knowledge base…')
        loading.setAlignment(Qt.AlignCenter)
        self.setCentralWidget(loading)
        self.tasks.submit(lambda: database_job(self.db.path, lambda db: True), self._ready,
                          lambda e: loading.setText('Initialization failed: '+e))

    def _ready(self, _):
        prefs = _load_prefs()
        self._prefs = prefs

        self.setWindowTitle(tr("app.title"))
        self.resize(1380, 940)

        central = QWidget()
        root = QHBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # ---- sidebar ---------------------------------------------
        self.sidebar = QFrame()
        self.sidebar.setObjectName("Sidebar")
        self.sidebar.setFixedWidth(236)
        side_lay = QVBoxLayout(self.sidebar)
        side_lay.setContentsMargins(12, 16, 12, 16)
        side_lay.setSpacing(6)
        mark = QLabel()
        mark.setPixmap(QPixmap(str(asset_path('assets','logo.svg'))).scaled(64,64,Qt.KeepAspectRatio,Qt.SmoothTransformation))
        side_lay.addWidget(mark)
        self.logo = QLabel()
        self.logo.setStyleSheet("font-size: 23px; font-weight: 700; color: #e6f8ff; background: transparent;")
        self.logo.setWordWrap(True)
        side_lay.addWidget(self.logo)
        self.subtitle = QLabel()
        self.subtitle.setProperty("class", "Muted")
        self.subtitle.setWordWrap(True)
        side_lay.addWidget(self.subtitle)
        side_lay.addSpacing(10)

        self.nav_buttons: list[QPushButton] = []
        for key in NAV_KEYS:
            btn = QPushButton(tr(key))
            btn.setCheckable(True)
            btn.setObjectName('NavBtn')
            btn.setIcon(QIcon(str(asset_path('assets', 'nav'+str(NAV_KEYS.index(key))+'.svg'))))
            btn.setIconSize(QSize(20,20))
            btn.clicked.connect(lambda _=False, k=key: self.navigate(
                NAV_KEYS.index(k)))
            side_lay.addWidget(btn)
            self.nav_buttons.append(btn)
        side_lay.addStretch(1)

        # quick toggles
        self.theme_toggle = QPushButton()
        self.theme_toggle.clicked.connect(self._quick_theme)
        self.lang_toggle = QPushButton()
        self.lang_toggle.clicked.connect(self._quick_lang)
        side_lay.addWidget(self.theme_toggle)
        side_lay.addWidget(self.lang_toggle)
        root.addWidget(self.sidebar)

        # ---- pages ------------------------------------------------
        self.stack = QStackedWidget()
        self.overview = OverviewPage(self.db)
        self.design = DesignPage(self.db)
        self.databases = DatabasePage(self.db)
        self.settings = SettingsPage(on_theme=self._set_theme,
                                     on_language=self._set_lang)
        self.about = AboutPage()
        for page in (self.overview, self.design, self.databases,
                     self.settings, self.about):
            self.stack.addWidget(page)
        self.overview._goto = self.navigate
        root.addWidget(self.stack, stretch=1)
        self.setCentralWidget(central)

        # restore prefs
        mode = prefs.get("theme", "light")
        if mode not in THEMES:
            mode = "light"
        self._apply_theme(mode)
        lang = prefs.get("language", "en")
        set_language(lang if lang in ("en", "fa") else "en")
        self.retranslate()
        self.navigate(0)
        self.token_badge=TokenBadge()
        self.statusBar().addPermanentWidget(self.token_badge,1)
        self.ready = True

    # ------------------------------------------------------------ nav
    def navigate(self, index: int) -> None:
        index = max(0, min(index, self.stack.count() - 1))
        self.stack.setCurrentIndex(index)
        for i, btn in enumerate(self.nav_buttons):
            btn.setChecked(i == index)
        if index == 1:
            self.design.reload_catalog()
        if index == 3:
            self.settings.refresh()

    def page_count(self) -> int:
        return self.stack.count()

    # ---------------------------------------------------------- theme
    def _apply_theme(self, mode: str) -> None:
        app = QApplication.instance()
        if app is not None:
            apply_theme(app, mode)
        if hasattr(self, 'settings'):
            self.settings.theme_combo.blockSignals(True)
            self.settings.theme_combo.setCurrentText(mode)
            self.settings.theme_combo.blockSignals(False)
        self._prefs["theme"] = mode
        _save_prefs(self._prefs)
        self._update_quick_buttons()

    def _set_theme(self, mode: str) -> None:
        if not self.ready:
            QTimer.singleShot(100, lambda: self._set_theme(mode))
            return
        self._apply_theme(mode)

    def _quick_theme(self) -> None:
        app = QApplication.instance()
        cur = self._prefs.get("theme", "light")
        self._apply_theme("dark" if cur == "light" else "light")


    # ------------------------------------------------------- language
    def _set_lang(self) -> None:
        self._prefs["language"] = get_language()
        _save_prefs(self._prefs)
        self.retranslate()

    def _quick_lang(self) -> None:
        set_language("fa" if get_language() == "en" else "en")
        self._set_lang()

    def _update_quick_buttons(self) -> None:
        mode = self._prefs.get("theme", "light")
        self.theme_toggle.setText(
            tr("nav.theme_dark") if mode == "light" else tr("nav.theme_light"))
        self.lang_toggle.setText(
            "فارسی" if get_language() == "en" else "English")

    # ------------------------------------------------------ retranslate
    def retranslate(self) -> None:
        self.setWindowTitle(tr("app.title"))
        self.logo.setText("DrugDesign")
        self.subtitle.setText("استودیوی پژوهش هوش مصنوعی" if get_language() == "fa" else "AI Research Studio / Peptides & Radiochemistry")
        for key, btn in zip(NAV_KEYS, self.nav_buttons):
            btn.setText(tr(key))
        self._update_quick_buttons()
        self.overview.retranslate()
        self.design.retranslate()
        self.databases.retranslate()
        self.settings.retranslate()
        self.about.retranslate()
        # RTL for Persian; font and layout updates never recreate pages.
        app = QApplication.instance()
        if app is not None:
            app.setFont(QFont('Vazirmatn' if get_language() == 'fa' else 'Segoe UI', 10))
        # RTL for Persian
        app = QApplication.instance()
        if app is not None:
            if get_language() == "fa":
                app.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
            else:
                app.setLayoutDirection(Qt.LayoutDirection.LeftToRight)

    # ------------------------------------------------------------ misc
    retranslate_ui = retranslate

    def closeEvent(self, event):
        # Never destroy QObject signal receivers while workers are running.
        if POOL.activeThreadCount():
            self.statusBar().showMessage('Finishing background tasks before closing (network requests have a timeout)…')
            event.ignore()
            QTimer.singleShot(500, self.close)
            return
        super().closeEvent(event)
