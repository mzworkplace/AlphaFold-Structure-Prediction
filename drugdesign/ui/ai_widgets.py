"""Small shared widgets: expandable safe HTTP diagnostics and provider-reported usage."""
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QGroupBox,QVBoxLayout,QPlainTextEdit,QLabel
from ..token_engine import USAGE

class DiagnosticsBox(QGroupBox):
    def __init__(self,parent=None):
        super().__init__('Request diagnostics · expand for HTTP status, masked URL and provider JSON',parent)
        self.setCheckable(True);self.setChecked(False)
        lay=QVBoxLayout(self);self.text=QPlainTextEdit();self.text.setReadOnly(True);self.text.setMaximumHeight(150)
        lay.addWidget(self.text);self.text.hide();self.toggled.connect(self.text.setVisible);self.hide()
    def report(self,message):
        self.text.setPlainText(str(message));self.show()
    def clear(self):
        self.text.clear();self.hide()

class TokenBadge(QLabel):
    def __init__(self,parent=None):
        super().__init__(parent)
        self.setWordWrap(True)
        self.setToolTip('Exact provider-reported counts, not estimated tokens. — means unreported. Session excludes cache hits; unsuccessful calls may have unreported billing. Gemini thinking tokens count as completion.')
        self.timer=QTimer(self);self.timer.setInterval(400);self.timer.timeout.connect(self.refresh);self.timer.start();self.refresh()
    def refresh(self):self.setText(USAGE.label())
