#!/usr/bin/env python3
"""DrugDesign — intelligent peptide & radiopharmaceutical design studio.

Entry point for the desktop application (and for `--selftest` verification).
"""

from __future__ import annotations

import argparse
import os
import sys


def _parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="DrugDesign",
        description="Intelligent peptide & radiopharmaceutical design studio")
    parser.add_argument("--selftest", action="store_true",
                        help="run the built-in verification suite and exit")
    parser.add_argument("--db", default=None,
                        help="override the SQLite database path")
    parser.add_argument("--lang", choices=["en", "fa"], default=None,
                        help="UI language override")
    parser.add_argument("--theme", choices=["light", "dark"], default=None,
                        help="UI theme override")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    args = _parse_args(argv)

    if args.selftest:
        from drugdesign.selftest import main as selftest_main
        return selftest_main()

    # Qt platform tolerance for headless CI / remote sessions
    os.environ.setdefault("QT_QPA_PLATFORM", "windows" if os.name == "nt"
                          else os.environ.get("QT_QPA_PLATFORM", "xcb"))

    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication

    from drugdesign import __version__
    from drugdesign.i18n import set_language
    from drugdesign.resources import register_fonts
    from drugdesign.ui.main_window import MainWindow, _load_prefs

    app = QApplication(sys.argv[:1])
    app.setApplicationName("DrugDesign")
    app.setApplicationDisplayName("DrugDesign")
    app.setApplicationVersion(__version__)
    app.setOrganizationName("DrugDesign")

    prefs = _load_prefs()
    lang = args.lang or prefs.get("language", "en")
    set_language(lang)
    if lang == "fa":
        app.setLayoutDirection(Qt.LayoutDirection.RightToLeft)

    families = register_fonts()
    if families:
        from PySide6.QtGui import QFont
        preferred = "Vazirmatn" if lang == "fa" else None
        fam = preferred if preferred and any(
            f.startswith(preferred) for f in families) else families[0]
        app.setFont(QFont(fam, 10))

    win = MainWindow(db_path=args.db)
    if args.theme:
        win._set_theme(args.theme)
    win.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
