"""Main application window: sidebar navigation, theming, i18n and pages."""

from __future__ import annotations

import json
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QApplication, QFrame, QHBoxLayout, QLabel,
                               QMainWindow, QPushButton, QStackedWidget,
                               QVBoxLayout, QWidget)

from ..db import Database
from ..i18n import get_language, set_language, tr
from ..resources import user_data_dir
from ..theme import THEMES, apply_theme
from .page_databases import DatabasePage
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
        self.db = Database(db_path) if db_path else Database()
        prefs = _load_prefs()
        self._prefs = prefs

        self.setWindowTitle(tr("app.title"))
        self.resize(1280, 840)

        central = QWidget()
        root = QHBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # ---- sidebar ---------------------------------------------
        self.sidebar = QFrame()
        self.sidebar.setObjectName("Sidebar")
        side_lay = QVBoxLayout(self.sidebar)
        side_lay.setContentsMargins(12, 16, 12, 16)
        side_lay.setSpacing(6)
        self.logo = QLabel()
        self.logo.setProperty("class", "Logo")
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

    # ------------------------------------------------------------ nav
    def navigate(self, index: int) -> None:
        index = max(0, min(index, self.stack.count() - 1))
        self.stack.setCurrentIndex(index)
        for i, btn in enumerate(self.nav_buttons):
            btn.setChecked(i == index)
        if index == 3:
            self.settings.refresh()

    def page_count(self) -> int:
        return self.stack.count()

    # ---------------------------------------------------------- theme
    def _apply_theme(self, mode: str) -> None:
        app = QApplication.instance()
        if app is not None:
            apply_theme(app, mode)
        self._prefs["theme"] = mode
        _save_prefs(self._prefs)
        self._update_quick_buttons()

    def _set_theme(self, mode: str) -> None:
        self._apply_theme(mode)

    def _quick_theme(self) -> None:
        app = QApplication.instance()
        cur = self._prefs.get("theme", "light")
        self._apply_theme("dark" if cur == "light" else "light")
        if app is not None:
            for w in app.allWidgets():
                w.update()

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
        self.logo.setText(tr("app.logo"))
        self.subtitle.setText(tr("app.subtitle"))
        for key, btn in zip(NAV_KEYS, self.nav_buttons):
            btn.setText(tr(key))
        self._update_quick_buttons()
        self.overview.retranslate()
        self.design.retranslate()
        self.databases.retranslate()
        self.settings.retranslate()
        self.about.retranslate()
        # RTL for Persian
        app = QApplication.instance()
        if app is not None:
            if get_language() == "fa":
                app.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
            else:
                app.setLayoutDirection(Qt.LayoutDirection.LeftToRight)

    # ------------------------------------------- acceptance design run
    def run_acceptance_design(self) -> dict:
        """Programmatic run of the acceptance query (used by --selftest)."""
        d = self.design

        def set_combo(combo, value: str) -> None:
            idx = combo.findText(value)
            if idx >= 0:
                combo.setCurrentIndex(idx)
            else:
                raise AssertionError(
                    f"combo value {value!r} not found in "
                    f"{[combo.itemText(i) for i in range(combo.count())]}")

        set_combo(d.cancer, "Breast Cancer")
        d._on_cancer_changed("Breast Cancer")
        # subtype stored as data
        found = False
        for i in range(d.subtype.count()):
            if str(d.subtype.itemData(i)) == "Triple-Negative (TNBC)":
                d.subtype.setCurrentIndex(i)
                found = True
                break
        if not found:
            # fall back to text match
            for i in range(d.subtype.count()):
                if "Triple-Negative" in d.subtype.itemText(i):
                    d.subtype.setCurrentIndex(i)
                    found = True
                    break
        assert found, "TNBC subtype not offered"
        set_combo(d.application, "Theranostic")
        set_combo(d.construct, "Peptide + Linker + Chelator")
        set_combo(d.mechanism, "Antagonist")
        set_combo(d.stability, "High Metabolic Stability")
        set_combo(d.half_life, "Long Half-Life")
        d.length.setValue(0)
        d.n_cand.setValue(10)
        d.run_design()
        assert d.result is not None, "design produced no result"
        return d.result

    # ------------------------------------------------------------ misc
    def closeEvent(self, event) -> None:  # noqa: N802
        try:
            self.db.close()
        except Exception:
            pass
        super().closeEvent(event)
