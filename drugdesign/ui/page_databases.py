"""Database page: manual CRUD for all curated databases (amino acids,
cancers/subtypes/receptors/targets, linkers, chelators, small molecules)
with search, add/edit dialogs and CSV/JSON import/export.
"""

from __future__ import annotations

import json
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QComboBox, QDialog, QDialogButtonBox,
                               QFileDialog, QFormLayout, QHBoxLayout,
                               QHeaderView, QLabel, QLineEdit, QListWidget,
                               QListWidgetItem, QMessageBox, QPushButton,
                               QTableWidget, QTableWidgetItem, QVBoxLayout,
                               QWidget)

from ..db import Database, TABLES
from ..i18n import tr

# Which logical database each physical table belongs to
GROUPS = [
    ("db.group_amino", ["amino_acids"]),
    ("db.group_cancer", ["receptors", "cancers"]),
    ("db.group_linkers", ["linkers"]),
    ("db.group_chelators", ["chelators"]),
    ("db.group_small", ["small_molecules"]),
]

# columns hidden in the grid (auto-computed or internal)
HIDDEN = {"id", "seed_order"}


class RowDialog(QDialog):
    """Generic add/edit dialog driven by table metadata."""

    def __init__(self, table: str, row: dict | None, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("db.edit_title", table=table))
        self.setMinimumWidth(560)
        self.table = table
        meta = TABLES.get(table, {})
        raw_cols = meta.get("columns", [])
        col_names = [c[0] if isinstance(c, (tuple, list)) else c
                     for c in raw_cols]
        edit_fields = meta.get("edit_fields") or [
            c for c in col_names if c not in ("mw", "logp", "charge_ph74")]
        self.fields: dict[str, QWidget] = {}
        form = QFormLayout(self)
        for col in edit_fields:
            value = "" if row is None else str(row.get(col, "") or "")
            widget = QLineEdit(value)
            widget.setPlaceholderText(col)
            self.fields[col] = widget
            form.addRow(QLabel(col), widget)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save
                                   | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)

    def values(self) -> dict:
        return {k: w.text().strip() for k, w in self.fields.items()}


from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QSplitter,QGroupBox,QTextBrowser,QTabWidget,QPlainTextEdit,QAbstractItemView
from .workers import Tasks,Busy,database_job
from .chat_panel import ChatPanel
from .. import research
from ..token_engine import compact
from .. import literature
from .structure_view import Structure2DView,Structure3DView
from ..i18n import get_language

class DatabasePage(QWidget):
    def __init__(self,db,parent=None):
        super().__init__(parent)
        self.path=db.path; self.current_table='amino_acids'; self.rows=[]; self._generation=0
        self.tasks=Tasks(self)
        root=QVBoxLayout(self)
        self.header=QLabel('Molecular databases'); self.header.setObjectName('H1'); root.addWidget(self.header)
        row=QHBoxLayout(); root.addLayout(row)
        self.group_combo=QComboBox()
        for t in TABLES:self.group_combo.addItem(t,t)
        row.addWidget(self.group_combo)
        self.search=QLineEdit(); self.search.setPlaceholderText('Search records…'); self.search.setClearButtonEnabled(True); row.addWidget(self.search,1)
        refresh=QPushButton('Refresh'); row.addWidget(refresh); refresh.clicked.connect(self.reload)
        self.busy=Busy(); root.addWidget(self.busy)
        self.split=QSplitter(Qt.Vertical); root.addWidget(self.split,1)
        self.grid=QTableWidget(); self.grid.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.grid.setEditTriggers(QAbstractItemView.NoEditTriggers); self.grid.setAlternatingRowColors(True)
        self.grid.setHorizontalScrollMode(QAbstractItemView.ScrollPerPixel)
        h=self.grid.horizontalHeader(); h.setSectionResizeMode(QHeaderView.Interactive); h.setMinimumSectionSize(100); h.setMaximumSectionSize(10000)
        self.split.addWidget(self.grid)
        self.inspector=QGroupBox('Detail Inspector · full record / structure'); self.inspector.setCheckable(True)
        il=QVBoxLayout(self.inspector); self.tabs=QTabWidget(); il.addWidget(self.tabs)
        self.details=QTextBrowser(); self.view2d=Structure2DView(); self.view3d=Structure3DView()
        self.tabs.addTab(self.details,'Complete record'); self.tabs.addTab(self.view2d,'2D'); self.tabs.addTab(self.view3d,'3D conformer')
        self.inspector.toggled.connect(self.tabs.setVisible); self.split.addWidget(self.inspector); self.split.setSizes([320,180])
        buttons=QHBoxLayout(); root.addLayout(buttons)
        for label,callback in [('Add',self.add_row),('Edit',self.edit_row),('Delete',self.delete_row),
            ('Import JSON',lambda:self.import_rows('json')),('Import CSV',lambda:self.import_rows('csv')),
            ('Export JSON',lambda:self.export_rows('json')),('Export CSV',lambda:self.export_rows('csv'))]:
            b=QPushButton(label); b.clicked.connect(callback); buttons.addWidget(b)
        self.chat=ChatPanel('AI Database Assistant · research & propose entries',self._context,self._preview)
        self.chat.runner=self._run_chat
        root.addWidget(self.chat)
        self.preview=QGroupBox('Preview & Add to Database · review identity, structure and verification status')
        pl=QVBoxLayout(self.preview); self.proposal=QPlainTextEdit(); self.proposal.setMaximumHeight(160); pl.addWidget(self.proposal)
        from .structure_view import Structure2DView
        self.preview_structure=Structure2DView();self.preview_structure.setMaximumHeight(180);pl.addWidget(self.preview_structure)
        self.approve=QPushButton('Validate with RDKit & Add to Database'); pl.addWidget(self.approve); root.addWidget(self.preview); self.preview.hide()
        self.approve.clicked.connect(self._approve)
        self.grid.itemSelectionChanged.connect(self._select)
        self.group_combo.currentIndexChanged.connect(self._table_changed)
        self.debounce=QTimer(self); self.debounce.setSingleShot(True); self.debounce.setInterval(250); self.debounce.timeout.connect(self.reload)
        self.search.textChanged.connect(lambda:self.debounce.start())
        self.retranslate(); self.reload()

    def _table_changed(self):
        self.current_table=self.group_combo.currentData(); self.reload()

    def reload(self):
        self._generation+=1; token=self._generation
        table=self.current_table; search=self.search.text().strip(); self.busy.start('Loading database…')
        self.tasks.submit(lambda:database_job(self.path,lambda db:db.list_rows(table,search)),
                          lambda rows:self._loaded(token,table,rows),lambda e:self._load_error(token,e))

    def _load_error(self,token,error):
        if token==self._generation:self._error(error)

    def _loaded(self,token,table,rows):
        if token!=self._generation:return
        self.busy.stop(); self.rows=rows
        keep=[c for c in TABLES[table]['columns'] if c[0] not in HIDDEN]
        self.grid.setUpdatesEnabled(False)
        self.grid.setRowCount(0); self.grid.setColumnCount(len(keep)); self.grid.setHorizontalHeaderLabels([c[1] for c in keep])
        self.grid.setRowCount(len(rows))
        for i,r in enumerate(rows):
            for j,c in enumerate(keep):
                item=QTableWidgetItem(str(r.get(c[0]) if r.get(c[0]) is not None else ''))
                item.setToolTip(item.text()); self.grid.setItem(i,j,item)
        self.grid.resizeColumnsToContents()
        fm=self.grid.fontMetrics()
        for j,c in enumerate(keep):
            self.grid.setColumnWidth(j,min(480,max(130,fm.horizontalAdvance(c[1])+38,self.grid.columnWidth(j))))
        self.grid.setUpdatesEnabled(True)
        self.header.setText(('پایگاه داده' if get_language()=='fa' else 'Molecular databases')+f' · {table} · {len(rows)} records')
        if rows:self.grid.selectRow(0)
        else:self.details.clear(); self.view2d.set_smiles(''); self.view3d.set_smiles('')

    def _select(self):
        i=self.grid.currentRow()
        if not 0<=i<len(self.rows):return
        table=self.current_table; rid=self.rows[i]['id']; generation=self._generation
        def show(record):
            if generation!=self._generation or self.current_table!=table:return
            current=self.grid.currentRow()
            if not 0<=current<len(self.rows) or self.rows[current]['id']!=rid:return
            if record:
                self.details.setPlainText(json.dumps(record,ensure_ascii=False,indent=2))
                smi=record.get('smiles') or record.get('motif_smiles') or ''
                self.view2d.set_smiles(smi); self.view3d.set_smiles(smi)
        self.tasks.submit(lambda:database_job(self.path,lambda db:db.get_row(table,rid)),show,self._error)

    def _write(self,fn,done=None):
        self.busy.start('Validating / updating database…')
        self.tasks.submit(lambda:database_job(self.path,fn),lambda result:self._written(result,done),self._error)

    def _written(self,result,done):
        self.busy.stop()
        if done:done(result)
        self.reload()

    def _error(self,e):
        self.busy.stop(); self.details.setPlainText('Error: '+str(e))
        QMessageBox.warning(self,'Database',str(e))

    def add_row(self):
        table=self.current_table; dlg=RowDialog(table,None,self)
        if dlg.exec()==QDialog.Accepted:
            data=dlg.values(); self._write(lambda db:db.insert(table,data))

    def edit_row(self):
        i=self.grid.currentRow()
        if not 0<=i<len(self.rows):return
        rid=self.rows[i]['id']; table=self.current_table
        def edit(row):
            if not row:return
            dlg=RowDialog(table,row,self)
            if dlg.exec()==QDialog.Accepted:
                data=dlg.values(); self._write(lambda db:db.update(table,rid,data))
        self.tasks.submit(lambda:database_job(self.path,lambda db:db.get_row(table,rid)),edit,self._error)

    def delete_row(self):
        i=self.grid.currentRow()
        if not 0<=i<len(self.rows):return
        rid=self.rows[i]['id']; table=self.current_table
        if QMessageBox.question(self,'Delete','Delete the selected record?')==QMessageBox.Yes:
            self._write(lambda db:db.delete(table,rid))

    def import_rows(self,kind):
        filename,_=QFileDialog.getOpenFileName(self,'Import records','',f'*.{kind}')
        if not filename:return
        table=self.current_table
        def work(db):
            import csv
            with open(filename,encoding='utf-8-sig',newline='') as f:
                rows=json.load(f) if kind=='json' else list(csv.DictReader(f))
            return db.import_rows(table,rows)
        self._write(work)

    def export_rows(self,kind):
        filename,_=QFileDialog.getSaveFileName(self,'Export records',f'{self.current_table}.{kind}',f'*.{kind}')
        if not filename:return
        table=self.current_table
        def work(db):
            text=db.export_json(table) if kind=='json' else db.export_csv(table)
            Path(filename).write_text(text,'utf-8-sig')
        self._write(work)

    def _context(self):
        return json.dumps({"table":self.current_table,"path":str(self.path)})

    @staticmethod
    def _run_chat(question,context,history,summary,settings,search,cache):
        data=json.loads(context)
        return research.database_chat(question,data["table"],history,summary,settings,search_enabled=search,use_cache=cache,path=data["path"])

    def _preview(self,obj):
        if 'entries' not in obj:return
        self._approved_evidence=self.chat.last_answer.sources if self.chat.last_answer else []
        self._resolved_preview=json.loads(json.dumps(obj['entries']))
        self.proposal.setReadOnly(True)
        self.proposal.setPlainText(json.dumps(obj,ensure_ascii=False,indent=2)); self.preview.show()
        rows=obj['entries']
        self.preview_structure.set_smiles((rows[0].get('smiles') or rows[0].get('motif_smiles','')) if rows else '')
        index=self.group_combo.findData(obj['table'])
        if index>=0:self.group_combo.setCurrentIndex(index)

    def _approve(self):
        try:
            obj=json.loads(self.proposal.toPlainText()); table=obj['table']; rows=obj['entries']
            if table not in TABLES:raise ValueError('Unsupported table.')
        except (ValueError,KeyError,TypeError) as e:self._error(str(e));return
        if QMessageBox.question(self,'Approve scientific records',
            'Have you verified the citations, structures and scientific claims? Add all entries atomically?')!=QMessageBox.Yes:return
        preview=json.loads(json.dumps(getattr(self,'_resolved_preview',[])))
        def verify_and_insert(db):
            from ..compounds import approve_rows
            return approve_rows(db,table,rows,preview)
        self._write(verify_and_insert,lambda _:self.preview.hide())

    def retranslate(self):
        self.header.setText('پایگاه داده‌های مولکولی' if get_language()=='fa' else 'Molecular databases')
        # Update labels only: never clear selectors, query SQLite or rebuild widgets.
    retranslate_ui=retranslate
