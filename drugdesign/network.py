"""Bounded HTTP, system proxy discovery, serialized cooldowns and safe diagnostics."""
from __future__ import annotations
import email.utils
import json
import random
import re
import threading
import time
from datetime import datetime, timezone
from urllib.parse import urlsplit, urlunsplit, parse_qsl, urlencode, quote
import requests

class NetworkError(ValueError):
    def __init__(self, status, url, detail, attempts=1):
        self.status, self.url, self.detail, self.attempts = status, url, detail, attempts
        super().__init__(f'HTTP {status if status is not None else "transport error"} · {url}\nAttempts: {attempts}\n{detail}')

def redact(text, secrets=()):
    text = str(text)
    for value in sorted((str(s) for s in secrets if s), key=len, reverse=True):
        text = text.replace(value, '[MASKED]').replace(quote(value, safe=''), '[MASKED]')
    text = re.sub(r'(?i)([?&](?:key|api_key|apikey|token)=)[^&\s"<>]+', r'\1[MASKED]', text)
    text = re.sub(r'(?i)(Bearer\s+)[\w.\-]+', r'\1[MASKED]', text)
    return text

def safe_url(url, secrets=()):
    p = urlsplit(url)
    query = [(k, '[MASKED]' if k.lower() in ('key','api_key','apikey','token') else v) for k,v in parse_qsl(p.query)]
    return redact(urlunsplit((p.scheme,p.netloc,p.path,urlencode(query),'')), secrets)

class Gate:
    def __init__(self):
        self.lock = threading.Lock()
        self.last = 0.0
    def wait(self, cooldown):
        delay = self.last + cooldown - time.monotonic()
        if delay > 0: time.sleep(delay)
        self.last = time.monotonic()

GATES = {name: Gate() for name in ('ai','pubmed','europepmc','web','chemical','protein')}

def retry_delay(header, attempt):
    """Retry-After is a minimum, not permission to retry earlier than backoff."""
    wait = 2 ** attempt + random.uniform(0, .5)
    if header:
        try:
            seconds = float(header)
        except ValueError:
            try:
                dt = email.utils.parsedate_to_datetime(header)
                if dt.tzinfo is None: dt = dt.replace(tzinfo=timezone.utc)
                seconds = (dt-datetime.now(timezone.utc)).total_seconds()
            except (ValueError,TypeError,OverflowError): seconds = 0
        wait = max(wait, seconds)
    return max(0,wait)

def request(url, *, payload=None, headers=None, method=None, scope='ai', cooldown=2.0,
            timeout=45, retries=3, max_wait=120, secrets=(), notify=None, max_bytes=4_000_000):
    """No redirect forwarding. Requests trust_env honors environment and Windows registry proxies.

    One gate spans every attempt/backoff: database chat, design and ping cannot burst.
    TLS certificate validation stays enabled. Bounded streamed reads limit memory.
    """
    gate = GATES[scope]
    all_secrets = tuple(secrets)
    clean_url = safe_url(url,all_secrets)
    with gate.lock, requests.Session() as session:
        session.trust_env = True
        for attempt in range(min(3,max(0,int(retries)))+1):
            gate.wait(max(0,float(cooldown)))
            try:
                deadline=time.monotonic()+timeout
                with session.request(method or ('POST' if payload is not None else 'GET'),url,
                        json=payload,headers=headers or {},timeout=(min(15,timeout),timeout),
                        allow_redirects=False,stream=True) as response:
                    status = response.status_code
                    data = bytearray()
                    for chunk in response.iter_content(16384):
                        if time.monotonic()>deadline:
                            raise NetworkError(status,clean_url,'Total response-read deadline exceeded.',attempt+1)
                        data.extend(chunk)
                        if len(data)>max_bytes:
                            raise NetworkError(status,clean_url,'Response exceeded byte limit.',attempt+1)
                    text = bytes(data).decode('utf-8',errors='replace')
                    if 200<=status<300:
                        return text
                    detail = redact(text[:16000],all_secrets) or response.reason
                    if len(text)>16000:detail+='\n[Error body truncated at 16,000 characters]'
                    if status in (429,503) and attempt<min(3,max(0,int(retries))):
                        wait = retry_delay(response.headers.get('Retry-After'),attempt)
                        if wait>max_wait:
                            raise NetworkError(status,clean_url,detail+f'\nRetry-After/backoff {wait:.1f}s exceeds wait budget {max_wait}s. No early retry sent.',attempt+1)
                        if notify: notify(f'HTTP {status}: retry {attempt+1}/3 in {wait:.1f}s')
                        time.sleep(wait)
                        continue
                    raise NetworkError(status,clean_url,detail,attempt+1)
            except NetworkError: raise
            except requests.RequestException as exc:
                raise NetworkError(None,clean_url,redact(str(exc),all_secrets),attempt+1) from None
    raise NetworkError(None,clean_url,'Request did not complete.')

def request_json(url, **kwargs):
    text = request(url, **kwargs)
    try: return json.loads(text)
    except ValueError:
        raise NetworkError(200,safe_url(url,kwargs.get('secrets',())),
                           'Expected JSON; received: '+redact(text[:2000],kwargs.get('secrets',()))) from None
