"""Reusable collapsible AI conversation with persistent in-session history."""
import json
from PySide6.QtWidgets import (QGroupBox,QVBoxLayout,QTextBrowser,QLineEdit,QPushButton,QHBoxLayout)
from .workers import Tasks, Busy
from .. import ai_client

class ChatPanel(QGroupBox):
    def __init__(self, title, context, on_json=None, parent=None):
        super().__init__(title,parent)
        self.setCheckable(True)
        self.context = context
        self.on_json = on_json
        self.history = []
        self.tasks = Tasks(self)
        root = QVBoxLayout(self)
        from PySide6.QtWidgets import QWidget
        self.body = QWidget()
        root.addWidget(self.body)
        lay = QVBoxLayout(self.body)
        self.log = QTextBrowser()
        self.log.setOpenExternalLinks(False)
        self.log.setMinimumHeight(110)
        self.log.setMaximumHeight(220)
        self.log.setPlainText('AI research assistant · proposals and citations need expert verification. Only send data you are permitted to share.')
        lay.addWidget(self.log)
        row = QHBoxLayout()
        self.input = QLineEdit()
        self.input.setPlaceholderText('Ask a follow-up or request a refinement…')
        self.send = QPushButton('Send')
        row.addWidget(self.input,1)
        row.addWidget(self.send)
        lay.addLayout(row)
        self.busy = Busy()
        lay.addWidget(self.busy)
        self.send.clicked.connect(self.ask)
        self.input.returnPressed.connect(self.ask)
        self.toggled.connect(self.body.setVisible)

    def ask(self):
        question = self.input.text().strip()
        if not question or self.tasks.jobs:
            return
        try:
            context = self.context()
        except Exception as exc:
            self.log.append(str(exc))
            return
        self.log.insertPlainText('\n\nYou: '+question)
        self.input.clear()
        messages = [{'role':'system','content':context}]+self.history[-12:]+[{'role':'user','content':question}]
        self.send.setEnabled(False)
        self.busy.start('Waiting for provider…')
        self.tasks.submit(lambda:ai_client.chat(messages), lambda text:self._done(question,text), self._error)

    def _done(self, question, text):
        self.history.extend([{'role':'user','content':question},{'role':'assistant','content':text}])
        self.history = self.history[-12:]
        self.log.insertPlainText('\n\nAI: '+text)
        self.busy.stop()
        self.send.setEnabled(True)
        if self.on_json:
            try:
                obj = ai_client.parse_json(text)
            except (ValueError,TypeError):
                return
            self.on_json(obj)

    def _error(self, text):
        self.log.insertPlainText('\n\nError: '+text)
        self.busy.stop()
        self.send.setEnabled(True)
