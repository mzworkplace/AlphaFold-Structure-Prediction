# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for DrugDesign.exe (Windows, slim one-file build).

Strategy: exclude every Qt module the app never imports (WebEngine, Quick,
Multimedia, ...), keep only what the UI needs (Core/Gui/Widgets/Svg/OpenGL/
OpenGLWidgets/DBus/Test), collect package data (fonts, i18n, assets, RDKit,
reportlab, pyqtgraph shaders) and prune Qt translations + QML payloads.
"""

import shutil

from PyInstaller.utils.hooks import collect_all, collect_data_files

# ---------------------------------------------------------------------------
# excluded modules
# ---------------------------------------------------------------------------
EXCLUDES = [
    # Qt: heavy / unused modules
    "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets",
    "PySide6.QtWebEngineQuick", "PySide6.QtWebChannel",
    "PySide6.QtWebSockets",
    "PySide6.QtQuick", "PySide6.QtQuickWidgets", "PySide6.QtQml",
    "PySide6.QtQuick2",
    "PySide6.Qt3DCore", "PySide6.Qt3DRender", "PySide6.Qt3DInput",
    "PySide6.Qt3DAnimation", "PySide6.Qt3DExtras", "PySide6.Qt3DLogic",
    "PySide6.Qt3DQuick",
    "PySide6.QtCharts", "PySide6.QtDataVisualization", "PySide6.QtGraphs",
    "PySide6.QtMultimedia", "PySide6.QtMultimediaWidgets",
    "PySide6.QtMultimediaQuick", "PySide6.QtSpatialAudio",
    "PySide6.QtPositioning", "PySide6.QtLocation", "PySide6.QtSensors",
    "PySide6.QtBluetooth", "PySide6.QtNfc", "PySide6.QtSerialPort",
    "PySide6.QtSerialBus",
    "PySide6.QtNetwork", "PySide6.QtSql",
    "PySide6.QtPdf", "PySide6.QtPdfWidgets",
    "PySide6.QtHelp", "PySide6.QtDesigner", "PySide6.QtUiTools",
    "PySide6.QtRemoteObjects", "PySide6.QtScxml",
    "PySide6.QtTextToSpeech", "PySide6.QtHttpServer",
    "PySide6.QtQuick3D",
    "PySide6.QtLabsAnimation", "PySide6.QtLabsPlatform",
    "PySide6.QtLabsSettings", "PySide6.QtLabsSharedImage",
    "PySide6.QtLabsFolderListModel", "PySide6.QtLabsQmlModels",
    "PySide6.QtLabsWavefrontMesh",
    "PySide6.QtBluetooth",
    # non-Qt
    "matplotlib", "pytest", "IPython", "jupyter", "tkinter",
    "PyQt5", "PyQt6", "PySide6.QtWebKit", "PySide6.QtWebKitWidgets",
    "setuptools", "pip", "wheel",
]

# ---------------------------------------------------------------------------
# data collection
# ---------------------------------------------------------------------------
import os
from pathlib import Path

datas = []
binaries = []
hiddenimports = []

# First-party data: resolve explicitly from the spec directory. (collect_all()
# cannot locate the repo-local `drugdesign` package while the spec executes.)
_SPEC_ROOT = Path(globals().get("SPECPATH", os.getcwd()))
for _sub in ("drugdesign/i18n", "drugdesign/fonts", "drugdesign/assets"):
    _p = _SPEC_ROOT / _sub
    if _p.exists():
        datas.append((str(_p), _sub.replace("\\", "/")))

# Installed packages: data/metadata needed at runtime.
for pkg in ("rdkit", "Bio", "reportlab", "pyqtgraph"):
    try:
        d, b, h = collect_all(pkg)
        datas += d
        binaries += b
        hiddenimports += h
    except Exception as exc:  # pragma: no cover
        print(f"WARN: collect_all({pkg}) failed: {exc}")

datas += collect_data_files("OpenGL", excludes=["**/tests/**"])

# ---------------------------------------------------------------------------
# analysis
# ---------------------------------------------------------------------------
a = Analysis(
    ["main.py"],
    pathex=[],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=EXCLUDES,
    noarchive=False,
    optimize=0,
)


def _prune(entries, needles):
    kept = []
    for entry in entries:
        raw = entry[0] if isinstance(entry, (tuple, list)) else entry
        path = str(raw).replace("\\", "/").lower()
        if any(n in path for n in needles):
            continue
        kept.append(entry)
    return kept


# Drop payloads the desktop app never loads (keeps size well under100 MB).
PRUNE = [
    "pyside6/qt/translations",   # app ships its own en/fa JSON translations
    "pyside6/qt/qml",            # no QML runtime
    "qtquickcontrols",
    "webengine",
    "multimedia",
    "/tests/",                   # never ship RDKit/Bio/pyqtgraph test suites
    "pyside6/qt/plugins/platformthemes",
]
a.datas = _prune(a.datas, PRUNE)
a.binaries = _prune(a.binaries, PRUNE)

# ---------------------------------------------------------------------------
# one-file executable
# ---------------------------------------------------------------------------
upx = shutil.which("upx") is not None or shutil.which("upx.exe") is not None

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="DrugDesign",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=upx,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,          # GUI app; --selftest writes a log file
    disable_windowed_traceback=True,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=str(_SPEC_ROOT / "drugdesign/assets/DrugDesign.ico"),
)
