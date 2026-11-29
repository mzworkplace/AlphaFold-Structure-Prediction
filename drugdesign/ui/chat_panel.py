"""Bounded, research-first conversation; network/search/verification stay on workers."""
from PySide6.QtWidgets import (QGroupBox,QVBoxLayout,QTextBrowser,QLineEdit,QPushButton,QHBoxLayout,QCheckBox,QWidget)
from PySide6.QtGui import QTextDocument,QTextDocumentFragment,QTextCursor
from PySide6.QtCore import Qt,QTimer
import unicodedata
from .workers import Tasks,Busy
from .ai_widgets import TokenBadge,DiagnosticsBox
from .. import ai_client,literature,research
import json
from ..token_engine import trim_history

class ChatPanel(QGroupBox):
    def __init__(self,title,context,on_json=None,parent=None):
        super().__init__(title,parent)
        self.setCheckable(True);self.context=context;self.on_json=on_json;self.runner=None
        self.history=[];self.summary='';self.last_question='';self.last_answer=None
        self.tasks=Tasks(self)
        root=QVBoxLayout(self);self.body=QWidget();root.addWidget(self.body);lay=QVBoxLayout(self.body)
        flags=QHBoxLayout();self.search_toggle=QCheckBox('Enable Web & Literature Search');self.search_toggle.setChecked(True)
        self.use_cache=QCheckBox('Use Cached');self.use_cache.setChecked(True)
        self.search_only=QPushButton('Search Only · no AI tokens')
        flags.addWidget(self.search_toggle);flags.addWidget(self.use_cache);flags.addWidget(self.search_only);lay.addLayout(flags)
        self.search_only.clicked.connect(self.search_literature)
        self.log=QTextBrowser();self.log.setOpenExternalLinks(False);self.log.setMinimumHeight(80);self.log.setMaximumHeight(160)
        self.log.setPlainText('Research assistant · retrieved evidence informs hypotheses, not proof. Cached results use no new model tokens. Search queries go to external services.')
        lay.addWidget(self.log)
        row=QHBoxLayout();self.input=QLineEdit();self.input.setMaxLength(2000);self.input.setPlaceholderText('Ask or refine a design / request records…')
        self.send=QPushButton('Send');self.force=QPushButton('Force Regenerate')
        row.addWidget(self.input,1);row.addWidget(self.send);row.addWidget(self.force);lay.addLayout(row)
        self.badge=TokenBadge();lay.addWidget(self.badge);self.diagnostics=DiagnosticsBox();lay.addWidget(self.diagnostics)
        self.busy=Busy();lay.addWidget(self.busy)
        self.send.clicked.connect(lambda:self.ask());self.force.clicked.connect(lambda:self.ask(force=True));self.input.returnPressed.connect(lambda:self.ask())
        self.toggled.connect(self.body.setVisible)
        self.progress_timer=QTimer(self);self.progress_timer.setInterval(200)
        self.progress_timer.timeout.connect(self._progress);self.progress_timer.start()

    def search_literature(self):
        if self.tasks.jobs:return
        try:context=self.context()
        except Exception as exc:self._error(str(exc));return
        question=self.input.text().strip()
        if not question:
            try:
                data=json.loads(context);req=data.get('request',{})
                question=req.get('target','')+' peptide ligand '+req.get('cancer','')
            except (ValueError,TypeError):question=str(context)+' scientific chemistry'
        settings=ai_client.load_settings();cache=self.use_cache.isChecked()
        self.send.setEnabled(False);self.force.setEnabled(False);self.search_only.setEnabled(False)
        self.busy.start('Searching literature · no AI request…')
        def work():
            result=literature.search(question,settings,use_cache=cache)
            return research.ResearchAnswer(('Cached search' if result.cached else 'Live search')+' · no AI tokens used.',result.sources,result.errors)
        self.tasks.submit(work,lambda answer:self._done(question,answer),self._error)

    def remember(self,question,text):
        self.history.extend([{'role':'user','content':question},{'role':'assistant','content':str(text)}])
        self.history,self.summary=trim_history(self.history,self.summary)

    def ask(self,force=False):
        question=self.input.text().strip() or (self.last_question if force else '')
        if not question or self.tasks.jobs:return
        try:context=self.context()
        except Exception as exc:self._error(str(exc));return
        if self.runner is None:self._error('No research workflow configured.');return
        self.last_question=question;self.append_message('You',question);self.input.clear()
        settings=ai_client.load_settings();history=list(self.history);summary=self.summary
        search=self.search_toggle.isChecked();cache=self.use_cache.isChecked() and not force
        self.send.setEnabled(False);self.force.setEnabled(False);self.search_only.setEnabled(False);self.busy.start('Researching sources / waiting for provider…');self.diagnostics.clear()
        self.tasks.submit(lambda:self.runner(question,context,history,summary,settings,search,cache),lambda answer:self._done(question,answer),self._error)

    def _done(self,question,answer):
        self.last_answer=answer;self.remember(question,answer.text)
        text=answer.text
        # Defense in depth: candidate JSON must never be rendered, even from another runner.
        proposal=research.extract_candidates(text)
        if proposal:
            text='Candidates received; local validation and table synchronization in progress.'
        self.append_message('AI',text)
        if answer.sources:
            self.append_message('Retrieved sources','\n\n'.join(r['id']+' · '+r['title']+' · '+r['url'] for r in answer.sources))
        if answer.errors:self.diagnostics.report('\n'.join(answer.errors))
        self.busy.stop();self.send.setEnabled(True);self.force.setEnabled(True);self.search_only.setEnabled(True);self.badge.refresh()
        if self.on_json and answer.payload:self.on_json(answer.payload)

    def _progress(self):
        if self.tasks.jobs:
            from ..token_engine import USAGE
            with USAGE.lock:stage=USAGE.status
            self.busy.label.setText(stage)

    def append_message(self,role,text):
        # Qt's Markdown renderer handles emphasis/tables; Unicode block direction preserves mixed scripts.
        doc=QTextDocument();doc.setMarkdown(str(text))
        block=doc.begin()
        while block.isValid():
            first=next((unicodedata.bidirectional(c) for c in block.text() if unicodedata.bidirectional(c) in ('L','R','AL')),'L')
            cursor=QTextCursor(block);fmt=cursor.blockFormat()
            fmt.setLayoutDirection(Qt.RightToLeft if first in ('R','AL') else Qt.LeftToRight)
            cursor.setBlockFormat(fmt);block=block.next()
        cursor=self.log.textCursor();cursor.movePosition(QTextCursor.End)
        cursor.insertText('\n\n'+role+':\n')
        cursor.setBlockFormat(doc.begin().blockFormat())
        cursor.insertFragment(QTextDocumentFragment(doc));self.log.setTextCursor(cursor)
        self.log.ensureCursorVisible()

    def _error(self,text):
        self.log.insertPlainText('\n\nRequest failed. Expand Request diagnostics for details.')
        self.diagnostics.report(text);self.busy.stop();self.send.setEnabled(True);self.force.setEnabled(True);self.search_only.setEnabled(True)
