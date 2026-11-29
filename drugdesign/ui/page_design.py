"""AI-only Design Studio; UI thread never performs network or chemistry work."""
from dataclasses import asdict
import json
from html import escape
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QWidget,QVBoxLayout,QHBoxLayout,QFormLayout,QComboBox,QLineEdit,
    QSpinBox,QPushButton,QLabel,QSplitter,QScrollArea,QGroupBox,QTableWidget,QTableWidgetItem,
    QTabWidget,QTextBrowser,QFileDialog,QHeaderView,QAbstractItemView)
from ..engine import DesignEngine,DesignRequest,DESIGN_SYSTEM,validate_candidate
from .. import ai_client,exporters
from ..i18n import get_language
from .workers import Tasks,Busy,database_job
from .chat_panel import ChatPanel
from .ai_widgets import DiagnosticsBox
from .. import research,literature
from ..token_engine import compact,clip
from .structure_view import Structure2DView,Structure3DView

class DesignPage(QWidget):
    def __init__(self, db, parent=None):
        super().__init__(parent)
        self.path = db.path
        self.tasks = Tasks(self)
        self.result = None
        self._catalog = {}
        self._busy = False
        self._request = None
        self._epoch = 0
        self.progress_timer=QTimer(self);self.progress_timer.setInterval(200)
        self.progress_timer.timeout.connect(self._progress);self.progress_timer.start()
        root = QVBoxLayout(self)
        self.title = QLabel('Design Studio')
        self.title.setObjectName('H1')
        root.addWidget(self.title)
        split = QSplitter(Qt.Horizontal)
        root.addWidget(split,1)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setMinimumWidth(280)
        scroll.setMaximumWidth(420)
        form_body = QWidget()
        form = QFormLayout(form_body)
        self.labels = []
        self.cancer = QComboBox()
        self.subtype = QComboBox()
        self.target = QComboBox()
        self.custom_target = QLineEdit()
        self.custom_target.setPlaceholderText('Custom target name')
        self.application = self.combo(['Theranostic','Diagnostic','Therapeutic'])
        self.construct = self.combo(['Peptide + Linker + Chelator','Bare Peptide Only'])
        self.mechanism = self.combo(['Antagonist','Agonist'])
        self.stability = self.combo(['High Metabolic Stability','Standard Stability'])
        self.half_life = self.combo(['Long Half-Life','Short Half-Life'])
        self.length = QSpinBox(); self.length.setRange(0,200); self.length.setSpecialValueText('AI optimal')
        self.n_cand = QSpinBox(); self.n_cand.setRange(1,10); self.n_cand.setValue(5)
        self.instructions = QLineEdit(); self.instructions.setPlaceholderText('Constraints, refinements, modifications…')
        for en,fa,w in [('Cancer','سرطان',self.cancer),('Subtype','زیرنوع',self.subtype),
            ('Target Receptor / Biomarker','گیرنده هدف / نشانگر',self.target),('Custom Target','هدف سفارشی',self.custom_target),
            ('Application Mode','کاربرد',self.application),('Construct Type','نوع ساختار',self.construct),
            ('Mechanism','مکانیسم',self.mechanism),('Metabolic Stability','پایداری متابولیک',self.stability),
            ('PK Half-Life Goal','هدف نیمه‌عمر',self.half_life),('Sequence Length','طول توالی',self.length),
            ('Number of Candidates','تعداد پیشنهادها',self.n_cand),('AI instructions','دستور به هوش مصنوعی',self.instructions)]:
            label=QLabel(en); label.setWordWrap(True); form.addRow(label,w); self.labels.append((label,en,fa))
        self.instructions.setMaxLength(1000)
        self.generate = QPushButton('Generate with AI'); self.generate.setObjectName('PrimaryBtn'); self.generate.setEnabled(False)
        form.addRow(self.generate)
        self.force_generate=QPushButton('Force Regenerate Design')
        self.force_generate.clicked.connect(lambda:self.run_design(force=True));form.addRow(self.force_generate)
        self.diagnostics=DiagnosticsBox();form.addRow(self.diagnostics)
        self.status=QLabel(); self.status.setWordWrap(True); form.addRow(self.status)
        self.busy=Busy(); form.addRow(self.busy)
        scroll.setWidget(form_body); split.addWidget(scroll)
        right=QWidget(); lay=QVBoxLayout(right); split.addWidget(right)
        notice=QLabel('RESEARCH ONLY · AI hypotheses, not validated therapeutics. No fabricated affinity or composite scores. Blank descriptors mean not applicable or unavailable.')
        notice.setWordWrap(True); lay.addWidget(notice)
        self.table=QTableWidget(0,9)
        self.table.setHorizontalHeaderLabels(['#','Target','Sequence / construct','Scaffold','MW','pI','GRAVY','Charge pH 7.4','Instability'])
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows); self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Interactive)
        self.table.setHorizontalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.table.setMaximumHeight(230); lay.addWidget(self.table)
        for j,width in enumerate([50,130,340,180,100,90,100]):self.table.setColumnWidth(j,width)
        tabs=QTabWidget(); lay.addWidget(tabs,1)
        self.rationale=QTextBrowser(); self.view2d=Structure2DView(); self.view3d=Structure3DView()
        tabs.addTab(self.rationale,'Rationale & local verification'); tabs.addTab(self.view2d,'2D'); tabs.addTab(self.view3d,'3D conformer')
        self.chat=ChatPanel('AI Design Chat · discuss or refine candidates',self._chat_context,self._chat_proposals)
        self.chat.runner=self._run_chat
        lay.addWidget(self.chat)
        ex=QHBoxLayout(); lay.addLayout(ex)
        for fmt in ('json','csv','sdf','html','pdf'):
            btn=QPushButton('Export '+fmt.upper()); btn.clicked.connect(lambda _,f=fmt:self.export(f)); ex.addWidget(btn)
        self.generate.clicked.connect(self.run_design)
        self.cancer.currentTextChanged.connect(self._on_cancer_changed)
        self.subtype.currentIndexChanged.connect(self._targets)
        self.target.currentIndexChanged.connect(self._custom_visibility)
        self.table.itemSelectionChanged.connect(self._on_select)
        self._custom_visibility()
        self.timer=QTimer(self); self.timer.setInterval(1500); self.timer.timeout.connect(self._availability); self.timer.start()
        self.retranslate()
        self.reload_catalog()

    def _custom_visibility(self):
        visible=self.target.currentText()=='Custom Target'
        self.custom_target.setVisible(visible)
        for label,en,fa in self.labels:
            if en=='Custom Target':label.setVisible(visible)

    @staticmethod
    def combo(items):
        w=QComboBox(); w.addItems(items); return w

    def reload_catalog(self):
        def read(db):
            return {c:{s['name']:db.targets_for(c,s['name']) for s in db.list_subtypes(c)} for c in db.list_cancers()}
        self.tasks.submit(lambda:database_job(self.path,read),self._set_catalog,self._error)

    def _set_catalog(self,catalog):
        old=self.cancer.currentText(); old_subtype=self.subtype.currentText(); old_target=self.target.currentText(); self._catalog=catalog
        self.cancer.blockSignals(True); self.cancer.clear(); self.cancer.addItems(list(catalog))
        idx=self.cancer.findText(old or 'Breast Cancer'); self.cancer.setCurrentIndex(max(0,idx)); self.cancer.blockSignals(False)
        self._on_cancer_changed(self.cancer.currentText())
        if self.cancer.currentText()==old:
            idx=self.subtype.findText(old_subtype)
            if idx>=0:self.subtype.setCurrentIndex(idx)
            idx=self.target.findText(old_target)
            if idx>=0:self.target.setCurrentIndex(idx)
        self._availability()

    def _on_cancer_changed(self,cancer):
        self.subtype.blockSignals(True); self.subtype.clear()
        for s in self._catalog.get(cancer,{}): self.subtype.addItem(s,s)
        idx=self.subtype.findText('Triple-Negative (TNBC)'); self.subtype.setCurrentIndex(max(0,idx))
        self.subtype.blockSignals(False); self._targets()

    def _targets(self):
        self.target.clear(); self.target.addItem('Auto-Select Optimal Target (AI)')
        rows=self._catalog.get(self.cancer.currentText(),{}).get(self.subtype.currentText(),[])
        self.target.addItems(sorted({r['receptor'] for r in rows})); self.target.addItem('Custom Target')

    def _current_request(self):
        target=self.custom_target.text().strip() if self.target.currentText()=='Custom Target' else self.target.currentText()
        if not target: raise ValueError('Enter a custom target.')
        return DesignRequest(cancer=self.cancer.currentText(),subtype=self.subtype.currentText(),
            target=target,application=self.application.currentText(),construct=self.construct.currentText(),
            mechanism=self.mechanism.currentText(),stability=self.stability.currentText(),half_life=self.half_life.currentText(),
            length=self.length.value() or None,n_candidates=self.n_cand.value(),instructions=self.instructions.text(),
            search_enabled=self.chat.search_toggle.isChecked(),use_cache=self.chat.use_cache.isChecked())

    def _progress(self):
        if self._busy:
            from ..token_engine import USAGE
            with USAGE.lock:stage=USAGE.status
            self.busy.label.setText(stage)

    def _availability(self):
        ok=ai_client.configured()
        self.generate.setEnabled(ok and not self._busy and bool(self._catalog))
        self.force_generate.setEnabled(ok and not self._busy and bool(self._catalog))
        if not ok and not self._busy:
            self.status.setText('AI required → Settings → AI Providers. Enable a provider and save your endpoint/model.')

    def run_design(self,force=False):
        if self._busy: return
        try: req=self._current_request()
        except ValueError as exc: self._error(str(exc)); return
        if not ai_client.configured(): self._availability(); return
        if force:req.use_cache=False
        self.diagnostics.clear()
        self._request=req; self._busy=True; self.generate.setEnabled(False); self.busy.start('AI design + local chemistry verification…')
        settings=ai_client.load_settings()
        history=list(self.chat.history)
        self.tasks.submit(lambda:database_job(self.path,lambda db:DesignEngine(db).design(req,settings,history)),self._done,self._error)

    def _done(self,res):
        self._busy=False; self.busy.stop(); self.result=res; self._request=res['request']; self._availability()
        self.status.setText(('Cached · ' if res.get('cached') else '')+f"{len(res['candidates'])} proposals for review. "+' '.join(res['errors']))
        if res.get('search_errors'):self.diagnostics.report('Partial search failures:\n'+'\n'.join(res['search_errors']))
        self.chat.remember('Design request: '+compact(asdict(res['request'])),
            compact([{'rank':c.rank,'target':c.receptor,'sequence':c.sequence,'scaffold':c.motif_name} for c in res['candidates']]))
        self._fill_table(res)
        if getattr(self,'_chat_loading',False):
            self._chat_loading=False
            self.chat.append_message('AI',f"{len(res['candidates'])} candidates generated and loaded into Design Studio. Select a row for rationale and locally assembled peptide 2D/3D.")

    def _error(self,text):
        self._busy=False; self._chat_loading=False; self.busy.stop(); self.status.setText("Request failed; expand diagnostics."); self.diagnostics.report(text); self._availability()

    def _fill_table(self,res):
        self.table.blockSignals(True)
        self.table.clearSelection();self.table.setCurrentCell(-1,-1)
        self.table.setRowCount(len(res['candidates']))
        for i,c in enumerate(res['candidates']):
            for j,v in enumerate([c.rank,c.receptor,c.sequence,c.motif_name,c.descriptors.get('mw'),c.descriptors.get('pi'),c.descriptors.get('gravy'),c.descriptors.get('net_charge_74'),c.descriptors.get('instability_index')]):
                item=QTableWidgetItem('—' if v is None else str(v)); item.setToolTip(item.text()); self.table.setItem(i,j,item)
        self.table.resizeColumnsToContents()
        for j in range(self.table.columnCount()): self.table.setColumnWidth(j,min(420,max(60,self.table.columnWidth(j))))
        if res['candidates']:self.table.selectRow(0)
        self.table.blockSignals(False)
        if res['candidates']:self._on_select()
        else:
            self.rationale.clear();self.view2d.set_smiles('');self.view3d.set_smiles('')

    def _on_select(self):
        i=self.table.currentRow()
        if not self.result or not 0<=i<len(self.result['candidates']): return
        c=self.result['candidates'][i]
        html='<h2>'+escape(c.receptor)+'</h2><p>'+escape(c.sequence)+'</p>'
        html+='<p>'+escape(f'Linker: {c.linker or "none"} · Chelator: {c.chelator or "none"} · Radioisotope: {c.isotope or "none"}')+'</p>'
        for k,v in c.rationale.items(): html+='<h3>'+escape(k)+'</h3><p>'+escape(str(v)).replace('\n','<br>')+'</p>'
        html+='<h3>Locally computed descriptors</h3><pre>'+escape(json.dumps(c.descriptors,ensure_ascii=False,indent=2))+'</pre>'
        html+='<h3>SMILES</h3><p>'+escape(c.smiles or 'Unavailable')+'</p>'
        self.rationale.setHtml(html); self.view2d.set_smiles(c.smiles); self.view3d.set_smiles(c.smiles)

    def _chat_context(self):
        if self._busy:raise ValueError('Please wait for the current candidate validation to finish.')
        self._chat_request=self._current_request()
        # Only three compact candidate summaries, never descriptors, structures or full rationales.
        candidates=[{'rank':c.rank,'target':c.receptor,'seq':clip(c.sequence,240),'scaf':clip(c.motif_name,100)}
                    for c in self.result['candidates'][:3]] if self.result else []
        return compact({'request':asdict(self._chat_request),'candidates':candidates,'db_path':str(self.path)})

    @staticmethod
    def _run_chat(question,context,history,summary,settings,search,cache):
        return research.design_chat(question,context,history,summary,settings,search_enabled=search,use_cache=cache)

    def _chat_proposals(self,obj):
        if 'proposal' not in obj:return
        self._chat_loading=True
        req=DesignRequest(**obj['request'])
        evidence=literature.SearchResult(**obj['evidence']) if obj.get('evidence') else None
        self.busy.start('Validating RDKit / Biopython → loading candidates…');self._busy=True;self._availability()
        text=json.dumps(obj['proposal'])
        self.tasks.submit(lambda:database_job(self.path,lambda db:DesignEngine(db).validate_response(text,req,evidence=evidence)),self._done,self._error)

    def export(self,fmt):
        if not self.result: return
        filename,_=QFileDialog.getSaveFileName(self,'Export research report',f'DrugDesign_v3.{fmt}',f'*.{fmt}')
        if not filename:return
        res=self.result
        self.tasks.submit(lambda:getattr(exporters,'export_'+fmt)(res,filename),lambda p:self.status.setText('Exported: '+str(p)),self._error)

    def retranslate(self):
        fa=get_language()=='fa'
        self.title.setText('استودیوی طراحی' if fa else 'Design Studio')
        for label,en,persian in self.labels: label.setText(persian if fa else en)
        self.generate.setText('طراحی با هوش مصنوعی' if fa else 'Generate with AI')
    retranslate_ui=retranslate
