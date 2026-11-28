"""Lab-grade light / dark themes as Qt stylesheets.

Colour tokens are defined once per theme and applied consistently so the
light <-> dark switch is instant (single setStyleSheet call) and persisted
by the settings layer.
"""

from __future__ import annotations

LIGHT = {
    "bg": "#f4f6fa",
    "surface": "#ffffff",
    "surface_alt": "#eef1f6",
    "border": "#d4dae3",
    "text": "#1b2430",
    "text_muted": "#5b6675",
    "accent": "#1f6feb",
    "accent_hover": "#1a5fd0",
    "accent_text": "#ffffff",
    "sidebar": "#10192b",
    "sidebar_text": "#dbe4f0",
    "sidebar_active": "#1f6feb",
    "good": "#1a7f37",
    "warn": "#b45309",
    "bad": "#c62828",
    "row_alt": "#f7f9fc",
    "selection": "#d6e4ff",
}

DARK = {
    "bg": "#0f141b",
    "surface": "#171e28",
    "surface_alt": "#1e2733",
    "border": "#2b3645",
    "text": "#e6edf5",
    "text_muted": "#93a1b3",
    "accent": "#4d8dfd",
    "accent_hover": "#6ba0ff",
    "accent_text": "#ffffff",
    "sidebar": "#0a0e14",
    "sidebar_text": "#c9d4e3",
    "sidebar_active": "#4d8dfd",
    "good": "#46c07a",
    "warn": "#e0a93f",
    "bad": "#ef6b6b",
    "row_alt": "#1b2431",
    "selection": "#24406b",
}


def build_qss(palette: dict[str, str]) -> str:
    """Generate the application stylesheet for a colour palette."""
    p = palette
    return f"""
    QWidget {{ background: {p['bg']}; color: {p['text']}; font-size: 13px; }}
    QMainWindow, #Sidebar {{ background: {p['sidebar']}; }}
    QLabel#SidebarTitle {{ color: #ffffff; font-size: 17px; font-weight: 700; padding: 14px 16px; }}
    QLabel#SidebarFooter {{ color: #8fa3bf; font-size: 11px; padding: 8px 14px; }}

    QPushButton {{
        background: {p['surface']}; color: {p['text']};
        border: 1px solid {p['border']}; border-radius: 6px;
        padding: 6px 14px; min-height: 22px;
    }}
    QPushButton:hover {{ background: {p['surface_alt']}; border-color: {p['accent']}; }}
    QPushButton:pressed {{ background: {p['selection']}; }}
    QPushButton#PrimaryBtn {{
        background: {p['accent']}; color: {p['accent_text']}; border: none; font-weight: 600;
    }}
    QPushButton#PrimaryBtn:hover {{ background: {p['accent_hover']}; }}
    QPushButton#NavBtn {{
        background: transparent; color: {p['sidebar_text']}; border: none; border-radius: 8px;
        text-align: left; padding: 10px 16px; font-size: 14px;
    }}
    QPushButton#NavBtn:hover {{ background: rgba(255,255,255,0.08); }}
    QPushButton#NavBtn:checked {{ background: {p['sidebar_active']}; color: #ffffff; font-weight: 600; }}
    QPushButton#DangerBtn {{ color: {p['bad']}; border-color: {p['bad']}; }}

    QFrame#Card, #Card {{
        background: {p['surface']}; border: 1px solid {p['border']};
        border-radius: 10px;
    }}
    QFrame#SidebarSeparator {{ background: {p['border']}; max-width: 1px; }}

    QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox, QTextEdit, QPlainTextEdit, QListView, QTreeView {{
        background: {p['surface']}; color: {p['text']};
        border: 1px solid {p['border']}; border-radius: 6px;
        padding: 5px 8px; selection-background-color: {p['selection']};
        selection-color: {p['text']};
    }}
    QComboBox::drop-down {{ border: none; width: 22px; }}
    QComboBox QAbstractItemView {{
        background: {p['surface']}; color: {p['text']};
        border: 1px solid {p['border']}; selection-background-color: {p['selection']};
    }}

    QTableView, QTableWidget {{
        background: {p['surface']}; alternate-background-color: {p['row_alt']};
        color: {p['text']}; border: 1px solid {p['border']}; border-radius: 8px;
        gridline-color: {p['border']}; selection-background-color: {p['selection']};
        selection-color: {p['text']};
    }}
    QTableView::item {{ padding: 5px 8px; }}
    QHeaderView::section {{
        background: {p['surface_alt']}; color: {p['text_muted']};
        border: none; border-right: 1px solid {p['border']}; border-bottom: 1px solid {p['border']};
        padding: 6px 8px; font-weight: 600;
    }}

    QTabWidget::pane {{ border: 1px solid {p['border']}; background: {p['surface']}; border-radius: 8px; }}
    QTabBar::tab {{
        background: {p['surface_alt']}; color: {p['text_muted']};
        border: 1px solid {p['border']}; border-bottom: none;
        padding: 7px 16px; border-top-left-radius: 6px; border-top-right-radius: 6px;
    }}
    QTabBar::tab:selected {{ background: {p['surface']}; color: {p['accent']}; font-weight: 600; }}

    QGroupBox {{
        background: {p['surface']}; border: 1px solid {p['border']};
        border-radius: 8px; margin-top: 14px; padding-top: 6px; font-weight: 600;
    }}
    QGroupBox::title {{ subcontrol-origin: margin; left: 12px; padding: 0 6px; color: {p['accent']}; }}

    QScrollBar:vertical {{ background: {p['bg']}; width: 11px; margin: 0; border-radius: 5px; }}
    QScrollBar::handle:vertical {{ background: {p['border']}; border-radius: 5px; min-height: 30px; }}
    QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; }}
    QScrollBar:horizontal {{ background: {p['bg']}; height: 11px; margin: 0; border-radius: 5px; }}
    QScrollBar::handle:horizontal {{ background: {p['border']}; border-radius: 5px; min-width: 30px; }}

    QSplitter::handle {{ background: {p['border']}; }}
    QStatusBar {{ background: {p['surface']}; color: {p['text_muted']}; border-top: 1px solid {p['border']}; }}
    QToolTip {{ background: {p['text']}; color: {p['bg']}; padding: 4px 6px; border: none; }}
    QCheckBox, QRadioButton {{ spacing: 6px; }}
    QProgressBar {{
        background: {p['surface_alt']}; border: 1px solid {p['border']};
        border-radius: 6px; text-align: center; color: {p['text']};
    }}
    QProgressBar::chunk {{ background: {p['accent']}; border-radius: 5px; }}
    QLabel#H1 {{ font-size: 21px; font-weight: 700; }}
    QLabel#H2 {{ font-size: 15px; font-weight: 600; }}
    QLabel#Muted {{ color: {p['text_muted']}; }}
    QLabel#ScoreGood {{ color: {p['good']}; font-weight: 700; }}
    QLabel#ScoreBad {{ color: {p['bad']}; font-weight: 700; }}
    """


def palette_for(mode: str) -> dict[str, str]:
    return DARK if mode == "dark" else LIGHT


def qss_for(mode: str) -> str:
    return build_qss(palette_for(mode))


THEMES = ("light", "dark")


def apply_theme(app, mode: str = "light") -> str:
    """Apply a full Qt theme (stylesheet + palette) to the application."""
    mode = mode if mode in THEMES else "light"
    try:
        app.setProperty("theme", mode)
        app.setStyleSheet(qss_for(mode))
        from PySide6.QtGui import QPalette, QColor
        pal_colors = palette_for(mode)
        qp = QPalette()
        mapping = {
            "window": QPalette.ColorRole.Window,
            "window_text": QPalette.ColorRole.WindowText,
            "base": QPalette.ColorRole.Base,
            "alternate_base": QPalette.ColorRole.AlternateBase,
            "text": QPalette.ColorRole.Text,
            "button": QPalette.ColorRole.Button,
            "button_text": QPalette.ColorRole.ButtonText,
            "bright_text": QPalette.ColorRole.BrightText,
            "highlight": QPalette.ColorRole.Highlight,
            "highlighted_text": QPalette.ColorRole.HighlightedText,
            "tool_tip": QPalette.ColorRole.ToolTipBase,
            "tool_tip_text": QPalette.ColorRole.ToolTipText,
            "link": QPalette.ColorRole.Link,
            "placeholder": QPalette.ColorRole.PlaceholderText,
        }
        for key, role in mapping.items():
            if key in pal_colors:
                qp.setColor(role, QColor(pal_colors[key]))
        app.setPalette(qp)
    except Exception:
        pass
    return mode
