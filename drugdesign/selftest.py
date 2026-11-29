"""DrugDesign self-test.

Run:  python -m drugdesign.selftest          (logic + optional GUI smoke)
      DrugDesign.exe --selftest              (same, from the packaged app)

Exit code 0 = all checks passed. Every check prints a PASS/FAIL line so the
run doubles as a verification report for CI.
"""

from __future__ import annotations

import os
import sys
import tempfile
import traceback
from pathlib import Path

PASS = 0
FAIL = 0
LOG_LINES: list[str] = []


def _attach_console() -> None:
    """Windowed (console=False) frozen builds: re-attach the parent console
    when running under a terminal (CI) so PASS/FAIL lines are visible."""
    if os.name != "nt":
        return
    try:
        import ctypes
        k32 = ctypes.windll.kernel32
        if not k32.AttachConsole(-1):
            return
        import io
        sys.stdout = io.TextIOWrapper(open(1, "wb", closefd=False),
                                      encoding="utf-8", errors="replace")
        sys.stderr = io.TextIOWrapper(open(2, "wb", closefd=False),
                                      encoding="utf-8", errors="replace")
    except Exception:
        pass


def _emit(line: str) -> None:
    LOG_LINES.append(line)
    try:
        print(line, flush=True)
    except Exception:
        pass


def _write_log() -> None:
    """Persist the report so packaged (windowed) builds can show results."""
    try:
        from .resources import user_data_dir
        path = Path(user_data_dir()) / "drugdesign_selftest.log"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("\n".join(LOG_LINES) + "\n", encoding="utf-8")
    except Exception:
        pass


def main():
    import time
    from types import SimpleNamespace
    from .db import Database
    from .engine import DesignEngine,DesignRequest
    from . import ai_client
    from .resources import asset_path,user_data_dir
    from .descriptors import rdkit_smiles_descriptors
    _attach_console()
    failures=[]
    def check(name,fn):
        try:fn();_emit('PASS '+name)
        except Exception as exc:
            failures.append(name);_emit('FAIL '+name+': '+str(exc));_emit(traceback.format_exc())
        _write_log()
    with tempfile.TemporaryDirectory() as td:
        path=Path(td)/'selftest.db'
        db=Database(path)
        def seed():
            assert db.count('amino_acids')>=40
            assert len(db.targets_for('Breast Cancer','Triple-Negative (TNBC)'))>=4
        check('curated SQLite seed and receptor catalog',seed)
        def gate():
            try:DesignEngine(db).design(DesignRequest('Breast Cancer','Triple-Negative (TNBC)'),dict(ai_client.DEFAULT_SETTINGS))
            except ValueError as e:assert 'AI required' in str(e)
            else:raise AssertionError('offline design must not generate candidates')
        check('strict AI gate / no heuristic fallback',gate)
        def chemistry():
            from rdkit import Chem
            from Bio.SeqUtils.ProtParam import ProteinAnalysis
            mol=Chem.MolFromSequence('RGD');smi=Chem.MolToSmiles(mol)
            assert 340<rdkit_smiles_descriptors(smi)['mw']<350
            assert 0<ProteinAnalysis('RGD').isoelectric_point()<14
        check('real RDKit and Biopython descriptors',chemistry)
        def assets():
            for name in ('light.qss','dark.qss','logo.svg','DrugDesign.ico'):
                assert asset_path('assets',name).stat().st_size>100
            from .i18n import set_language,tr
            set_language('fa');assert tr('nav.design')!='nav.design';set_language('en')
        check('bundled QSS / icons / translation assets',assets)
        db.close()
        os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
        from PySide6.QtWidgets import QApplication,QHeaderView,QAbstractItemView
        from PySide6.QtCore import QTimer
        app=QApplication.instance() or QApplication([])
        from .resources import register_fonts
        register_fonts()
        from .ui.main_window import MainWindow
        from .ui.workers import POOL
        win=MainWindow(str(path));win.show()
        def wait_until(predicate,timeout=30):
            start=time.monotonic()
            while not predicate():
                app.processEvents();time.sleep(.005)
                if time.monotonic()-start>timeout:raise AssertionError('background initialization timed out')
        def gui():
            wait_until(lambda:win.ready)
            wait_until(lambda:POOL.activeThreadCount()==0)
            for _ in range(6):app.processEvents()
            assert win.page_count()==5
            win.navigate(2)
            assert win.databases.grid.rowCount()>0
            assert win.databases.grid.horizontalHeader().sectionResizeMode(0)==QHeaderView.Interactive
            assert win.databases.grid.horizontalScrollMode()==QAbstractItemView.ScrollPerPixel
            win.databases.grid.setColumnWidth(0,301);assert win.databases.grid.columnWidth(0)==301
            assert win.databases.grid.item(0,0).toolTip()
            assert win.databases.details.toPlainText()
            assert win.design.chat.isVisible()==False  # stacked page not selected
        check('GUI startup / resizable database / inspector',gui)
        def toggles():
            identities=[id(win.stack.widget(i)) for i in range(win.stack.count())]
            before=win.design.cancer.currentText();group=win.databases.current_table
            query_methods=('count','list_rows','list_cancers','list_subtypes','targets_for')
            originals={name:getattr(Database,name) for name in query_methods}
            def forbidden(*args,**kwargs):raise AssertionError('translation queried SQLite')
            for name in query_methods:setattr(Database,name,forbidden)
            start=time.monotonic()
            try:
                for _ in range(8):
                    win._quick_theme();win._quick_lang();app.processEvents()
            finally:
                for name,fn in originals.items():setattr(Database,name,fn)
            duration=time.monotonic()-start
            assert identities==[id(win.stack.widget(i)) for i in range(win.stack.count())]
            assert before==win.design.cancer.currentText() and group==win.databases.current_table
            assert duration<8, f'toggle stress took {duration:.2f}s'
            _emit(f'INFO 16 appearance toggles: {duration:.3f}s; widget identities preserved; no SQLite queries')
        check('theme/language reentrancy regression + RTL stress',toggles)
        def controls():
            win.navigate(1);wait_until(lambda:POOL.activeThreadCount()==0)
            app.processEvents()
            assert win.design.target.findText('CXCR4')>=0
            assert win.design.target.findText('Custom Target')>=0
            win.design.target.setCurrentText('CXCR4')
            catalog=win.design._catalog
            win.design._set_catalog(catalog)
            assert win.design.target.currentText()=='CXCR4'
            assert win.settings.ai_provider.findText('custom')>=0
            assert win.settings.ai_model.isEditable()
        check('target selector / integrated chat / custom provider controls',controls)
        def responsiveness():
            ticks=[];done=[]
            timer=QTimer();timer.setInterval(10);timer.timeout.connect(lambda:ticks.append(1));timer.start()
            win.tasks.submit(lambda:(time.sleep(.3),'done')[1],lambda value:done.append(value))
            wait_until(lambda:done)
            timer.stop();assert len(ticks)>=5
            _emit(f'INFO GUI heartbeat during background task: {len(ticks)} ticks')
        check('non-blocking task heartbeat',responsiveness)
        def structures():
            from .ui.structure_view import svg_2d,Structure3DView
            assert '<svg' in svg_2d('CCO')
            geometry,elements=Structure3DView._embed('CCO')
            assert geometry and len(geometry[0])==len(elements)
        check('real 2D SVG and 3D ETKDG embedding',structures)
        # Capture actual Qt UI for artifact review; no fabricated application screenshot.
        try:
            win.navigate(1);app.processEvents()
            win.grab().save(str(Path(user_data_dir())/'DrugDesign_v2_studio.png'))
            win.navigate(2);app.processEvents()
            win.grab().save(str(Path(user_data_dir())/'DrugDesign_v2_databases.png'))
        except Exception:pass
        wait_until(lambda:POOL.activeThreadCount()==0)
        app.processEvents();win.close();app.processEvents()
    _emit(f'RESULT {9-len(failures)}/9 checks passed')
    _write_log()
    return 1 if failures else 0

if __name__=='__main__':
    raise SystemExit(main())
