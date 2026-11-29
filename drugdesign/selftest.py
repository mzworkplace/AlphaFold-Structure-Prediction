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
    failures=[];checks=[]
    def check(name,fn):
        checks.append(name)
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
        def v3_transport():
            s={**ai_client.DEFAULT_SETTINGS,'enabled':True,'api_key':'selftest-placeholder','provider':'gemini',
               'model':'models/gemini-test','base_url':'https://generativelanguage.googleapis.com/v1beta/openai/'}
            protocol,url,headers,payload=ai_client.build_request([{'role':'user','content':'Say OK'}],s,'ping')
            assert protocol=='openai' and url.endswith('/v1beta/openai/chat/completions')
            assert payload['model']=='gemini-test' and payload['max_tokens']==5
            s['base_url']='https://generativelanguage.googleapis.com/v1beta/'
            protocol,url,headers,payload=ai_client.build_request([{'role':'user','content':'Say OK'}],s,'ping')
            assert protocol=='gemini' and '/models/gemini-test:generateContent?' in url
            assert 'Authorization' not in headers and payload['generationConfig']['maxOutputTokens']==5
        check('v3 Gemini native/compatible normalization + shared five-token ping',v3_transport)
        def v3_tokens():
            from .token_engine import ResponseCache,UsageLedger
            from .engine import compact_context
            import json
            context=compact_context(db,DesignRequest('Breast Cancer','Triple-Negative (TNBC)',target='CXCR4'))
            assert len(context['linkers'])<=4 and len(context['chelators'])<=4
            assert len(json.dumps(context).encode())<6000
            cache=ResponseCache(Path(td)/'cache.db');cache.put('fixture',{'text':'storage-check'})
            assert cache.get('fixture')['text']=='storage-check';cache.clear();assert cache.get('fixture') is None
            usage=UsageLedger();usage.record(7,2);usage.record(0,0,True);assert usage.prompt+usage.completion==9
        check('v3 context limits / SQLite cache / reported usage accounting',v3_tokens)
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
            assert win.design.chat.search_toggle.isChecked() and win.databases.chat.search_toggle.isChecked()
            assert win.settings.protocol.findText('gemini')>=0
            assert win.design.chat.force.text()=='Force Regenerate'
            assert 'Session' in win.token_badge.text()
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
        def upgrade_workflows():
            # CONTROLLED PROVIDER FIXTURES ONLY — never scientific designs or a live model claim.
            import json
            from unittest.mock import patch
            from . import literature,compounds
            from .token_engine import AIText
            from rdkit import Chem
            target=['Trop-2']
            def fixture_chat(messages,settings=None,**kwargs):
                if kwargs.get('task')=='plan':return AIText(json.dumps({'tools':[]}))
                rows=[]
                for seq in ('ARGDG','ARGDS','ARGDA','ARGDV','ARGDT'):
                    rows.append(dict(t=target[0],seq=seq,pep=seq,par='',lin=seq,lk='TXA',ch='DOTA',iso='177Lu',
                        mech='Antagonist',scaf='CONTROLLED TEST FIXTURE',why='Transport test only; no biological claim.',
                        smi='O=C(O)CCCc1ccc(I)cc1',refs=[],unc='Not a real design',insp='De novo hypothesis',diff='TEST ONLY'))
                return AIText('```json\n'+json.dumps({'candidates':rows})+'\n```')
            settings={**ai_client.DEFAULT_SETTINGS,'enabled':True,'api_key':'CONTROLLED TEST ONLY'}
            search=lambda *a,**k:literature.SearchResult('CONTROLLED TEST',[],['Controlled offline literature fixture'])
            win.navigate(1)
            with patch.object(ai_client,'load_settings',return_value=settings),patch.object(ai_client,'chat',side_effect=fixture_chat),patch.object(literature,'search',side_effect=search):
                page=win.design
                page.cancer.setCurrentText('Breast Cancer');page.subtype.setCurrentText('Triple-Negative (TNBC)')
                page.target.setCurrentText('Trop-2');page.n_cand.setValue(5)
                page.run_design()
                wait_until(lambda:not page._busy)
                assert page.table.rowCount()==5 and page.table.currentRow()==0
                assert 'De Novo / Needs Literature Verification' in page.rationale.toPlainText()
                wait_until(lambda:page.view3d._coords is not None)
                assert page.view2d._svg.renderer().isValid()
                first=page.result['candidates'][0]
                assert first.descriptors['mw']>450 and first.descriptors['net_charge_74'] is not None
                assert page.view3d._smiles==first.smiles and not first.conjugate_smiles
                _emit('INFO CONTROLLED Trop-2 button: 5/5; empty refs accepted; local peptide descriptors and automatic 2D/3D')
                # Use actual catalog Glioblastoma/EGFR when present, otherwise explicit custom target.
                target[0]='EGFR';page.cancer.setCurrentText('Glioblastoma')
                if page.target.findText('EGFR')>=0:page.target.setCurrentText('EGFR')
                else:page.target.setCurrentText('Custom Target');page.custom_target.setText('EGFR')
                page.chat.input.setText('پپتیدم را با دقت طراحی کن');page.chat.ask()
                wait_until(lambda:page.chat.last_answer is not None and not page.chat.tasks.jobs and not page._busy)
                assert page.table.rowCount()==5 and page.table.currentRow()==0
                assert all(c.receptor=='EGFR' for c in page.result['candidates'])
                assert '"candidates"' not in page.chat.log.toPlainText() and 'generated and loaded' in page.chat.log.toPlainText()
                wait_until(lambda:page.view3d._coords is not None)
                assert page.result['candidates'][0].smiles==page.view3d._smiles
                _emit('INFO CONTROLLED Persian EGFR chat: JSON hidden; 5/5 table sync; first-row rationale and automatic peptide views')
            # Test automatic offline identity fallback and actual human-approval callback, without a public-network dependency.
            win.navigate(2);database=win.databases
            wait_until(lambda:not database.tasks.jobs)
            index=database.group_combo.findData('linkers');database.group_combo.setCurrentIndex(index)
            wait_until(lambda:not database.tasks.jobs)
            with patch.object(compounds,'request_json',side_effect=ValueError('CONTROLLED offline fixture')):
                database.chat.input.setText('Search and add linker TXA (Tranexamic acid)');database.chat.ask()
                wait_until(lambda:database.chat.last_answer is not None and not database.chat.tasks.jobs)
            assert database.preview.isVisible() and 'OFFLINE BUILT-IN' in database.proposal.toPlainText()
            assert '**' not in database.chat.log.toPlainText() and '157.21' in database.chat.log.toPlainText()
            # Exercise mixed Persian/English block direction and rich emphasis.
            database.chat.append_message('AI','**بررسی ساختار** TXA و EGFR')
            assert '**' not in database.chat.log.toPlainText()
            last=database.chat.log.document().lastBlock()
            from PySide6.QtCore import Qt
            assert last.blockFormat().layoutDirection()==Qt.RightToLeft
            from PySide6.QtWidgets import QMessageBox
            with patch.object(QMessageBox,'question',return_value=QMessageBox.Yes):database._approve()
            wait_until(lambda:not database.tasks.jobs)
            probe=Database(path)
            try:
                row=probe.conn.execute("SELECT mw,notes FROM linkers WHERE name='Tranexamic acid'").fetchone()
                assert row and 157<row['mw']<158 and 'OFFLINE BUILT-IN' in row['notes']
            finally:probe.close()
            _emit('INFO CONTROLLED TXA: automatic built-in fallback + RDKit + Markdown/RTL + approved atomic insert; no manual chemistry fields')
        check('v3 upgrade controlled Trop-2 / Persian EGFR / TXA workflows',upgrade_workflows)
        # Capture actual Qt UI for artifact review; no fabricated application screenshot.
        try:
            win.navigate(1);app.processEvents()
            win.grab().save(str(Path(user_data_dir())/'DrugDesign_v3_studio.png'))
            win.navigate(2);app.processEvents()
            win.grab().save(str(Path(user_data_dir())/'DrugDesign_v3_databases.png'))
        except Exception:pass
        win.design.view3d.set_smiles('');win.databases.view3d.set_smiles('')
        app.processEvents()
        wait_until(lambda:POOL.activeThreadCount()==0)
        app.processEvents();win.close();app.processEvents()
    _emit(f'RESULT {len(checks)-len(failures)}/{len(checks)} checks passed')
    _write_log()
    return 1 if failures else 0

if __name__=='__main__':
    raise SystemExit(main())
