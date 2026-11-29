"""Compact context, extractive history, SQLite response cache and honest token ledger."""
from __future__ import annotations
import hashlib
import json
import sqlite3
import threading
import time
from pathlib import Path
from contextlib import contextmanager
from .resources import user_data_dir

TASK_CAPS = {'design':6000, 'design_chat':6000, 'database':2200, 'chat':1800, 'plan':500, 'ping':5}

def compact(value):
    return json.dumps(value,ensure_ascii=False,separators=(',',':'),sort_keys=True)

def clip(text,limit):
    text = ' '.join(str(text).split())
    return text if len(text)<=limit else text[:max(0,limit-16)]+' [truncated]'

def trim_history(history,summary=''):
    """Keep four recent exchanges. Older user intents are extractively summarized, never invented."""
    history=list(history)
    older=history[:-8]
    if older:
        intents='; '.join(clip(m.get('content',''),100) for m in older if m.get('role')=='user')
        prior=summary.replace('Earlier user intents: ','').replace('. Latest archived intents: ','; ').rstrip('.')
        prior=prior[-180:]
        summary='Earlier user intents: '+clip(prior,180)+'. Latest archived intents: '+clip(intents,220)+'.'
    # Single enormous turns are visibly bounded; no implicit unlimited history.
    recent=[{'role':m['role'],'content':clip(m['content'],2000)} for m in history[-8:] if m.get('role') in ('user','assistant')]
    return recent,summary

def history_messages(history,summary=''):
    recent,summary=trim_history(history,summary)
    return ([{'role':'system','content':summary}] if summary else [])+recent

def bound_messages(messages,limit=20000):
    """Fail before billing rather than silently discard a scientific constraint."""
    if len(compact(messages).encode('utf-8'))>limit:
        raise ValueError('Prompt exceeds the 20 KB budget. Shorten instructions or start a new chat; no request was sent.')
    return messages

class AIText(str):
    def __new__(cls,text,*,usage=None,cached=False):
        obj=super().__new__(cls,text);obj.usage=usage or {};obj.cached=cached;return obj

class UsageLedger:
    def __init__(self):
        self.lock=threading.Lock();self.prompt=0;self.completion=0;self.unknown=0;self.last={};self.status='Ready'
    def record(self,prompt=None,completion=None,cached=False):
        with self.lock:
            if not cached:
                if prompt is not None:self.prompt+=prompt
                if completion is not None:self.completion+=completion
                if prompt is None or completion is None:self.unknown+=1
            self.last=dict(prompt=prompt,completion=completion,cached=cached)
            self.status='Cache hit · 0 new billed tokens' if cached else 'Response received'
    def note(self,status):
        with self.lock:self.status=status
    def label(self):
        with self.lock:
            p=self.last.get('prompt');c=self.last.get('completion')
            counts=f'Prompt {p if p is not None else "—"} / Completion {c if c is not None else "—"} / Session {self.prompt+self.completion}'
            if self.unknown:counts+=f' (+{self.unknown} unreported calls)'
            return counts+' · '+self.status

USAGE=UsageLedger()

class ResponseCache:
    """Exact-request cache scoped to endpoint, model, task, credentials and full parameters.

    No keys or plaintext prompt stored. Results can contain proprietary science;
    user can bypass/clear, and cache expires after seven days, with 250-entry bound.
    """
    def __init__(self,path=None):
        self.path=Path(path) if path else Path(user_data_dir())/'ai_cache.sqlite3'
    @contextmanager
    def connect(self):
        self.path.parent.mkdir(parents=True,exist_ok=True)
        db=sqlite3.connect(self.path,timeout=15)
        db.execute('CREATE TABLE IF NOT EXISTS responses (key TEXT PRIMARY KEY, value TEXT NOT NULL, created REAL NOT NULL)')
        try:
            with db:yield db
        finally:db.close()
    def get(self,key,max_age=7*86400):
        with self.connect() as db:
            row=db.execute('SELECT value FROM responses WHERE key=? AND created>?',(key,time.time()-max_age)).fetchone()
        return json.loads(row[0]) if row else None
    def put(self,key,value):
        with self.connect() as db:
            db.execute('INSERT OR REPLACE INTO responses VALUES(?,?,?)',(key,compact(value),time.time()))
            db.execute('DELETE FROM responses WHERE key NOT IN (SELECT key FROM responses ORDER BY created DESC LIMIT 250)')
    def delete(self,key):
        with self.connect() as db:db.execute('DELETE FROM responses WHERE key=?',(key,))
    def clear(self):
        with self.connect() as db:db.execute('DELETE FROM responses')

def cache_key(value):
    return hashlib.sha256(compact(value).encode()).hexdigest()
