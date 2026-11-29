"""Bounded, research-first conversation; network/search/verification stay on workers."""
from PySide6.QtWidgets import (QGroupBox,QVBoxLayout,QTextBrowser,QLineEdit,QPushButton,QHBoxLayout,QCheckBox,QWidget)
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
        self.last_question=question;self.log.insertPlainText('\n\nYou: '+question);self.input.clear()
        settings=ai_client.load_settings();history=list(self.history);summary=self.summary
        search=self.search_toggle.isChecked();cache=self.use_cache.isChecked() and not force
        self.send.setEnabled(False);self.force.setEnabled(False);self.search_only.setEnabled(False);self.busy.start('Researching sources / waiting for provider…');self.diagnostics.clear()
        self.tasks.submit(lambda:self.runner(question,context,history,summary,settings,search,cache),lambda answer:self._done(question,answer),self._error)

    def _done(self,question,answer):
        self.last_answer=answer;self.remember(question,answer.text)
        self.log.insertPlainText('\n\nAI: '+answer.text)
        if answer.sources:
            self.log.insertPlainText('\n\nRetrieved sources:\n'+'\n'.join(r['id']+' · '+r['title']+' · '+r['url'] for r in answer.sources))
        if answer.errors:self.diagnostics.report('\n'.join(answer.errors))
        self.busy.stop();self.send.setEnabled(True);self.force.setEnabled(True);self.search_only.setEnabled(True);self.badge.refresh()
        if self.on_json and answer.payload:self.on_json(answer.payload)

    def _error(self,text):
        self.log.insertPlainText('\n\nRequest failed. Expand Request diagnostics for details.')
        self.diagnostics.report(text);self.busy.stop();self.send.setEnabled(True);self.force.setEnabled(True);self.search_only.setEnabled(True)
