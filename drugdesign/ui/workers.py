"""Bounded background tasks with queued, GUI-thread result delivery."""
from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal, Slot
from PySide6.QtWidgets import QWidget, QVBoxLayout, QProgressBar, QLabel

POOL = QThreadPool.globalInstance()
POOL.setMaxThreadCount(4)

class Signals(QObject):
    result = Signal(object)
    error = Signal(str)
    finished = Signal()

class Task(QRunnable):
    def __init__(self, fn):
        super().__init__()
        self.fn = fn
        self.signals = Signals()
    @Slot()
    def run(self):
        try:
            self.signals.result.emit(self.fn())
        except Exception as exc:
            self.signals.error.emit(str(exc))
        finally:
            self.signals.finished.emit()

class Tasks(QObject):
    """Own callbacks on the GUI thread; retain jobs until queued completion."""
    def __init__(self, parent):
        super().__init__(parent)
        self.jobs = {}
    def submit(self, fn, done, error=None):
        job = Task(fn)
        self.jobs[id(job)] = (job, done, error)
        job.signals.result.connect(self._result)
        job.signals.error.connect(self._error)
        job.signals.finished.connect(self._finished)
        POOL.start(job)
    @Slot(object)
    def _result(self, value):
        entry = next((v for v in self.jobs.values() if v[0].signals == self.sender()),None)
        if entry:
            entry[1](value)
    @Slot(str)
    def _error(self, message):
        entry = next((v for v in self.jobs.values() if v[0].signals == self.sender()),None)
        if entry and entry[2]:
            entry[2](message)
    @Slot()
    def _finished(self):
        key = next((k for k,v in self.jobs.items() if v[0].signals == self.sender()),None)
        if key is not None:
            del self.jobs[key]

class Busy(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0,0,0,0)
        self.label = QLabel()
        self.bar = QProgressBar()
        self.bar.setRange(0,0)
        self.bar.setMaximumHeight(5)
        self.bar.setTextVisible(False)
        lay.addWidget(self.label)
        lay.addWidget(self.bar)
        self.hide()
    def start(self, text='Working…'):
        self.label.setText(text)
        self.show()
    def stop(self):
        self.hide()

def database_job(path, fn):
    from ..db import Database
    db = Database(path)
    try:
        return fn(db)
    finally:
        db.close()
