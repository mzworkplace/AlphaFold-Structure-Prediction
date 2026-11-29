"""Resource path helpers that work both in development and inside a frozen
PyInstaller bundle (one-file or one-dir)."""

from __future__ import annotations

import os
import sys
from pathlib import Path


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def bundle_dir() -> Path:
    """Directory where bundled data files live."""
    if is_frozen():
        # one-file: PyInstaller extracts to sys._MEIPASS; one-dir: next to exe
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            return Path(meipass)
        return Path(sys.executable).resolve().parent
    # development: the `drugdesign` package directory
    return Path(__file__).resolve().parent


def asset_path(*parts: str) -> Path:
    """Resolve a bundled data file in dev and frozen (one-file/one-dir) layouts."""
    base = bundle_dir()
    direct = base.joinpath(*parts)
    if is_frozen():
        # PyInstaller keeps package data under <_MEIPASS>/drugdesign/...
        candidates = [
            base.joinpath("drugdesign", *parts),   # one-file / one-dir package path
            base.joinpath(*parts),                 # flat layout
        ]
        try:
            exedir = Path(sys.executable).resolve().parent
            candidates.append(exedir.joinpath("drugdesign", *parts))
            candidates.append(exedir.joinpath(*parts))
        except Exception:
            pass
        for cand in candidates:
            if cand.exists():
                return cand
        return candidates[0]
    return direct


def asset_uri(*parts: str) -> str:
    """file:// URI for assets (used for QWebEngine / QSvgRenderer)."""
    return asset_path(*parts).as_uri()


def user_data_dir() -> Path:
    """Per-user writable data directory (SQLite DB, settings, exports)."""
    if os.name == "nt":
        base = Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming"))
        d = base / "DrugDesign"
    else:
        d = Path.home() / ".drugdesign"
    d.mkdir(parents=True, exist_ok=True)
    return d


def database_path() -> Path:
    return user_data_dir() / "drugdesign.db"


def settings_file() -> Path:
    return user_data_dir() / "settings.json"


def font_files() -> list[Path]:
    """Bundled Vazirmatn TTFs (Persian UI) — dev tree and frozen builds."""
    candidates: list[Path] = []
    try:
        if is_frozen():
            for base in (bundle_dir() / "fonts", bundle_dir() / "drugdesign" / "fonts"):
                candidates.extend(sorted(base.glob("Vazirmatn-*.ttf")))
        else:
            here = Path(__file__).resolve().parent / "fonts"
            candidates.extend(sorted(here.glob("Vazirmatn-*.ttf")))
    except Exception:
        pass
    return [p for p in candidates if p.exists()]


def register_fonts() -> list[str]:
    """Load bundled fonts into Qt; returns the family names registered."""
    files = font_files()
    if not files:
        return []
    try:
        from PySide6.QtGui import QFontDatabase
        ids: list[int] = []
        for path in files:
            fid = QFontDatabase.addApplicationFont(str(path))
            if fid >= 0:
                ids.append(fid)
        families: list[str] = []
        for fid in ids:
            families.extend(QFontDatabase.applicationFontFamilies(fid))
        return sorted(set(families))
    except Exception:
        return []
