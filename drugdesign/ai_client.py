"""Provider-neutral AI transport. No offline design fallback; secrets use Windows DPAPI."""
from __future__ import annotations
import base64
import ctypes
import json
import os
import time
import urllib.request
import urllib.error
from pathlib import Path
from urllib.parse import urlparse, quote
from .resources import user_data_dir

PROVIDER_DEFAULTS = {
    'openai': ('https://api.openai.com/v1', 'gpt-4o-mini'),
    'anthropic': ('https://api.anthropic.com/v1', 'claude-sonnet-4-5'),
    'gemini': ('https://generativelanguage.googleapis.com/v1beta', 'gemini-2.5-flash'),
    'openrouter': ('https://openrouter.ai/api/v1', 'openai/gpt-4o-mini'),
    'deepseek': ('https://api.deepseek.com/v1', 'deepseek-chat'),
    'groq': ('https://api.groq.com/openai/v1', 'llama-3.3-70b-versatile'),
    'together': ('https://api.together.xyz/v1', 'meta-llama/Llama-3.3-70B-Instruct-Turbo'),
    'mistral': ('https://api.mistral.ai/v1', 'mistral-small-latest'),
    'xai': ('https://api.x.ai/v1', 'grok-3-mini'),
    'fireworks': ('https://api.fireworks.ai/inference/v1', 'accounts/fireworks/models/llama-v3p3-70b-instruct'),
    'perplexity': ('https://api.perplexity.ai', 'sonar'),
    'ollama': ('http://localhost:11434/v1', 'llama3.2'),
    'lmstudio': ('http://localhost:1234/v1', 'local-model'),
    'custom': ('', ''),
}
PROVIDER_DEFAULTS = {k: dict(base_url=v[0], model=v[1]) for k,v in PROVIDER_DEFAULTS.items()}
DEFAULT_SETTINGS = dict(enabled=False, provider='openai', provider_name='', base_url='', api_key='', model='',
                        custom_headers={}, temperature=0.3, max_tokens=8192, timeout_seconds=120)
_SESSION_SECRET = ''

def settings_path():
    return Path(user_data_dir()) / 'ai_settings.json'

class _Blob(ctypes.Structure):
    _fields_ = [('size', ctypes.c_ulong), ('data', ctypes.POINTER(ctypes.c_ubyte))]

def _dpapi(data: bytes, decrypt=False) -> bytes:
    buf = ctypes.create_string_buffer(data)
    src = _Blob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_ubyte)))
    dest = _Blob()
    crypt = ctypes.windll.crypt32
    if decrypt:
        ok = crypt.CryptUnprotectData(ctypes.byref(src), None, None, None, None, 1, ctypes.byref(dest))
    else:
        ok = crypt.CryptProtectData(ctypes.byref(src), 'DrugDesign', None, None, None, 1, ctypes.byref(dest))
    if not ok:
        raise OSError('Windows credential encryption failed')
    try:
        return ctypes.string_at(dest.data, dest.size)
    finally:
        ctypes.windll.kernel32.LocalFree(dest.data)

def load_settings():
    s = dict(DEFAULT_SETTINGS)
    try:
        raw = json.loads(settings_path().read_text('utf-8'))
        s.update({k:v for k,v in raw.items() if k in s and k != 'api_key'})
        if raw.get('api_key'):
            # Migrate v1 plaintext credentials immediately; never leave them in JSON.
            s['api_key'] = str(raw['api_key'])
            save_settings(s)
            return s
        if raw.get('secret_dpapi') and os.name == 'nt':
            secret = json.loads(_dpapi(base64.b64decode(raw['secret_dpapi']), True))
            s.update(secret)
        else:
            s.update(json.loads(_SESSION_SECRET or '{}'))
    except (OSError, ValueError, TypeError):
        pass
    return s

def save_settings(settings):
    global _SESSION_SECRET
    s = {**DEFAULT_SETTINGS, **settings}
    _validate(s)
    secret = json.dumps({'api_key': s.pop('api_key', ''), 'custom_headers': s.pop('custom_headers', {})})
    if os.name == 'nt':
        s['secret_dpapi'] = base64.b64encode(_dpapi(secret.encode())).decode()
    else:
        _SESSION_SECRET = secret  # never persist plaintext credentials on unsupported OS
    p = settings_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix('.tmp')
    tmp.write_text(json.dumps(s, indent=2), 'utf-8')
    tmp.chmod(0o600)
    tmp.replace(p)
    return p

def _validate(s):
    d = PROVIDER_DEFAULTS.get(s.get('provider'), {})
    url = urlparse(s.get('base_url') or d.get('base_url', ''))
    if url.scheme not in ('http','https') or not url.hostname or url.username or url.password or url.query or url.fragment:
        raise ValueError('Enter a valid Base URL without credentials, query or fragment.')
    if url.scheme != 'https' and url.hostname not in ('localhost','127.0.0.1','::1'):
        raise ValueError('Remote providers require HTTPS. HTTP is allowed only for loopback local servers.')
    h = s.get('custom_headers') or {}
    if not isinstance(h, dict) or any(not isinstance(k,str) or not isinstance(v,str) or '\n' in k+v or '\r' in k+v for k,v in h.items()):
        raise ValueError('Custom HTTP Headers must be a JSON object of strings.')
    if any(k.lower() in ('host','content-length') for k in h):
        raise ValueError('Host and Content-Length overrides are not allowed.')
    if not 0 <= float(s.get('temperature', .3)) <= 2 or not 64 <= int(s.get('max_tokens',8192)) <= 65536:
        raise ValueError('Invalid temperature or token limit.')
    return url

def configured(s=None):
    s = load_settings() if s is None else s
    try:
        url = _validate(s)
        d = PROVIDER_DEFAULTS.get(s.get('provider'), {})
        return bool(s.get('enabled') and (s.get('model') or d.get('model')) and
                    (s.get('api_key') or url.hostname in ('localhost','127.0.0.1','::1')))
    except (ValueError, TypeError):
        return False

class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None

def _request(s, suffix, payload=None):
    _validate(s)
    provider = s.get('provider')
    d = PROVIDER_DEFAULTS.get(provider, {})
    base = (s.get('base_url') or d.get('base_url','')).rstrip('/')
    headers = {'Content-Type':'application/json'}
    key = s.get('api_key','')
    if provider == 'anthropic':
        headers.update({'x-api-key': key, 'anthropic-version':'2023-06-01'})
    elif provider == 'gemini':
        headers['x-goog-api-key'] = key
    elif key:
        headers['Authorization'] = 'Bearer '+key
    headers.update(s.get('custom_headers') or {})
    req = urllib.request.Request(base+suffix, data=json.dumps(payload).encode() if payload is not None else None, headers=headers)
    try:
        with urllib.request.build_opener(_NoRedirect).open(req, timeout=min(180,max(5,int(s.get('timeout_seconds',120))))) as response:
            raw = response.read(4_000_001)
            if len(raw)>4_000_000:
                raise ValueError('Provider response exceeds 4 MB limit.')
            return json.loads(raw)
    except urllib.error.HTTPError as exc:
        raise ValueError(f'Provider HTTP {exc.code}. Check credentials, endpoint, model and quota.') from None
    except (urllib.error.URLError, TimeoutError, OSError):
        raise ValueError('Provider connection failed or timed out. Check the endpoint and network.') from None

def chat(messages, settings=None):
    s = load_settings() if settings is None else dict(settings)
    if not configured(s):
        raise ValueError('Configure and enable an AI provider in Settings → AI Providers. No local design fallback exists.')
    p = s.get('provider')
    model = s.get('model') or PROVIDER_DEFAULTS[p]['model']
    tokens = int(s.get('max_tokens',8192))
    temp = float(s.get('temperature',.3))
    if p == 'anthropic':
        body = _request(s, '/messages', dict(model=model, max_tokens=tokens, temperature=temp,
            system='\n'.join(m['content'] for m in messages if m['role']=='system'),
            messages=[m for m in messages if m['role']!='system']))
        text = ''.join(b.get('text','') for b in body.get('content',[]) if b.get('type')=='text')
    elif p == 'gemini':
        body = _request(s, '/models/'+quote(model.removeprefix('models/'),safe='')+':generateContent', {
            'systemInstruction':{'parts':[{'text': '\n'.join(m['content'] for m in messages if m['role']=='system')}]},
            'contents':[{'role':'model' if m['role']=='assistant' else 'user','parts':[{'text':m['content']}]} for m in messages if m['role']!='system'],
            'generationConfig':{'temperature':temp,'maxOutputTokens':tokens}})
        text = ''.join(b.get('text','') for b in body.get('candidates',[{}])[0].get('content',{}).get('parts',[]))
    else:
        body = _request(s, '/chat/completions', dict(model=model, messages=messages, temperature=temp, max_tokens=tokens))
        text = body.get('choices',[{}])[0].get('message',{}).get('content','')
    if not isinstance(text,str) or not text.strip():
        raise ValueError('Provider returned no text (possibly a refusal or token limit).')
    return text

def fetch_models(settings):
    p = settings.get('provider')
    body = _request(settings, '/models')
    rows = body.get('models',[]) if p=='gemini' else body.get('data',[])
    return sorted({r.get('id') or r.get('name','').removeprefix('models/') for r in rows if r.get('id') or r.get('name')})

def test_connection(settings):
    start = time.monotonic()
    try:
        chat([{'role':'user','content':'Reply only OK.'}], {**settings,'enabled':True,'max_tokens':64})
        return True, f'Connection OK · {time.monotonic()-start:.2f} s'
    except Exception as exc:
        return False, str(exc)

def parse_json(text):
    text = text.strip()
    if text.startswith('```'):
        text = text.split('\n',1)[1].rsplit('```',1)[0]
    obj = json.loads(text)
    if not isinstance(obj,dict):
        raise ValueError('AI response must be a JSON object.')
    return obj
