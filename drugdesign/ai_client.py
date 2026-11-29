"""Provider-neutral AI transport. No offline design fallback; secrets use Windows DPAPI."""
from __future__ import annotations
import base64
import ctypes
import json
import os
import time
import urllib.request
import urllib.error
from . import network
from .token_engine import TASK_CAPS, ResponseCache, AIText, USAGE, bound_messages, cache_key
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
                        custom_headers={}, temperature=0.3, max_tokens=6000, timeout_seconds=45,
                        protocol='auto', cooldown_seconds=3.0, max_retries=3, use_cache=True,
                        web_provider='duckduckgo', web_api_key='', search_enabled=True)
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
        s.update({k:v for k,v in raw.items() if k in s and k not in ('api_key','web_api_key','custom_headers')})
        s['max_tokens']=min(12000,int(s.get('max_tokens',6000)))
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
    secret = json.dumps({'api_key': s.pop('api_key', ''), 'custom_headers': s.pop('custom_headers', {}),
                         'web_api_key': s.pop('web_api_key', '')})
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
    url = urlparse(str(s.get('base_url') or d.get('base_url', '')).strip().rstrip('/'))
    if url.scheme not in ('http','https') or not url.hostname or url.username or url.password or url.query or url.fragment:
        raise ValueError('Enter a valid Base URL without credentials, query or fragment.')
    if url.scheme != 'https' and url.hostname not in ('localhost','127.0.0.1','::1'):
        raise ValueError('Remote providers require HTTPS. HTTP is allowed only for loopback local servers.')
    h = s.get('custom_headers') or {}
    if not isinstance(h, dict) or any(not isinstance(k,str) or not isinstance(v,str) or '\n' in k+v or '\r' in k+v for k,v in h.items()):
        raise ValueError('Custom HTTP Headers must be a JSON object of strings.')
    if any(k.lower() in ('host','content-length') for k in h):
        raise ValueError('Host and Content-Length overrides are not allowed.')
    if not 0 <= float(s.get('temperature', .3)) <= 2 or not 1 <= int(s.get('max_tokens',6000)) <= 12000:
        raise ValueError('Invalid temperature or token limit.')
    if not 0 <= float(s.get('cooldown_seconds',3)) <= 120 or not 0 <= int(s.get('max_retries',3)) <= 3:
        raise ValueError('Cooldown must be 0–120 seconds; retries 0–3.')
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

def normalize(settings):
    """Accept API roots or pasted endpoint paths, without doubling endpoint suffixes."""
    _validate(settings)
    p = settings.get('provider','openai')
    defaults = PROVIDER_DEFAULTS.get(p,{})
    base = str(settings.get('base_url') or defaults.get('base_url','')).strip().rstrip('/')
    protocol = settings.get('protocol','auto')
    if protocol == 'auto':
        if '/openai' in urlparse(base).path or base.endswith('/chat/completions'):
            protocol = 'openai'
        else:
            protocol = 'gemini' if p=='gemini' else 'anthropic' if p=='anthropic' else 'openai'
    if protocol not in ('openai','gemini','anthropic'):
        raise ValueError('Choose auto, openai, gemini or anthropic protocol.')
    for suffix in ('/chat/completions','/messages'):
        if base.endswith(suffix):base=base[:-len(suffix)]
    if '/models/' in base and ':generateContent' in base:
        base=base.split('/models/',1)[0]
    if base.endswith('/models'):base=base[:-7]
    if protocol=='gemini' and urlparse(base).path in ('','/'):
        base+='/v1beta'
    if protocol=='openai' and urlparse(base).hostname=='api.openai.com' and not urlparse(base).path:
        base+='/v1'
    model=str(settings.get('model') or defaults.get('model','')).strip()
    if protocol=='gemini' or p=='gemini' or urlparse(base).hostname=='generativelanguage.googleapis.com':
        while model.startswith('models/'):model=model[7:]
    if not model or any(c in model for c in ('\r','\n','?','#')):
        raise ValueError('Enter a valid Model ID (not a URL).')
    return protocol,base,model

def build_request(messages,settings,task='chat'):
    protocol,base,model=normalize(settings)
    messages=bound_messages(messages)
    tokens=min(int(settings.get('max_tokens',6000)),TASK_CAPS.get(task,1800))
    if task=='ping':tokens=5
    temp=float(settings.get('temperature',.3))
    key=settings.get('api_key','')
    headers={'Content-Type':'application/json'}
    if protocol=='gemini':
        # Native REST API uses its documented key query, never Bearer/OpenAI payloads.
        url=base+'/models/'+quote(model,safe='')+':generateContent?key='+quote(key,safe='')
        payload={'systemInstruction':{'parts':[{'text':'\n'.join(m['content'] for m in messages if m['role']=='system')}]},
                 'contents':[{'role':'model' if m['role']=='assistant' else 'user','parts':[{'text':m['content']}]} for m in messages if m['role']!='system'],
                 'generationConfig':{'temperature':temp,'maxOutputTokens':tokens}}
        if not payload['systemInstruction']['parts'][0]['text']:payload.pop('systemInstruction')
    elif protocol=='anthropic':
        url=base+'/messages';headers.update({'x-api-key':key,'anthropic-version':'2023-06-01'})
        payload=dict(model=model,max_tokens=tokens,temperature=temp,system='\n'.join(m['content'] for m in messages if m['role']=='system'),
                     messages=[m for m in messages if m['role']!='system'])
    else:
        url=base+'/chat/completions'
        if key:headers['Authorization']='Bearer '+key
        payload=dict(model=model,messages=messages,max_tokens=tokens,temperature=temp)
        if model.startswith(('gpt-5','o1','o3','o4')):
            payload['max_completion_tokens']=payload.pop('max_tokens');payload.pop('temperature',None)
    custom=settings.get('custom_headers') or {}
    # Do not accidentally mix vendor authorization formats via stale custom headers.
    forbidden={'authorization','x-api-key','x-goog-api-key','anthropic-version'}
    headers.update({k:v for k,v in custom.items() if k.lower() not in forbidden})
    return protocol,url,headers,payload

def _call(url,headers,settings,payload=None):
    secret_values=[settings.get('api_key',''),settings.get('web_api_key','')]+list((settings.get('custom_headers') or {}).values())
    return network.request_json(url,payload=payload,headers=headers,scope='ai',
        cooldown=float(settings.get('cooldown_seconds',3)),timeout=int(settings.get('timeout_seconds',45)),
        retries=int(settings.get('max_retries',3)),secrets=secret_values,notify=USAGE.note)

def _extract(protocol,body):
    if protocol=='anthropic':
        text=''.join(b.get('text','') for b in body.get('content',[]) if b.get('type')=='text')
        usage=body.get('usage') or {};p=usage.get('input_tokens');c=usage.get('output_tokens')
        if p is not None:p+=usage.get('cache_read_input_tokens',0)+usage.get('cache_creation_input_tokens',0)
        truncated=body.get('stop_reason')=='max_tokens'
    elif protocol=='gemini':
        candidates=body.get('candidates') or [{}]
        text=''.join(b.get('text','') for b in candidates[0].get('content',{}).get('parts',[]) if not b.get('thought'))
        usage=body.get('usageMetadata') or {};p=usage.get('promptTokenCount');c=usage.get('candidatesTokenCount')
        # Thinking tokens are completion-side consumption, not free context.
        if c is not None:c+=usage.get('thoughtsTokenCount',0)
        truncated=candidates[0].get('finishReason')=='MAX_TOKENS'
    else:
        choices=body.get('choices') or [{}]
        text=choices[0].get('message',{}).get('content','')
        usage=body.get('usage') or {};p=usage.get('prompt_tokens');c=usage.get('completion_tokens')
        truncated=choices[0].get('finish_reason')=='length'
    p=p if isinstance(p,int) and p>=0 else None
    c=c if isinstance(c,int) and c>=0 else None
    return text,p,c,truncated

def chat(messages,settings=None,*,task='chat',use_cache=None):
    s=load_settings() if settings is None else {**DEFAULT_SETTINGS,**settings}
    if not configured(s):
        raise ValueError('Configure and enable an AI provider in Settings → AI Providers. No local design fallback exists.')
    protocol,url,headers,payload=build_request(messages,s,task)
    key=cache_key({'v':3,'url':url,'headers':headers,'payload':payload,'task':task})
    cache=ResponseCache()
    enabled=bool(s.get('use_cache',True) if use_cache is None else use_cache) and task!='ping'
    if enabled:
        found=cache.get(key)
        if found:
            USAGE.record(0,0,cached=True)
            return AIText(found['text'],usage={'prompt':0,'completion':0},cached=True)
    USAGE.note('Queued / requesting provider…')
    try:body=_call(url,headers,s,payload)
    except Exception:
        USAGE.record();USAGE.note('Request failed; provider billing/usage unreported');raise
    text,p,c,truncated=_extract(protocol,body)
    USAGE.record(p,c)
    if not isinstance(text,str) or not text.strip():
        if task=='ping' and truncated:return AIText('Endpoint accepted ping (five-token cap reached).',usage={'prompt':p,'completion':c})
        raise ValueError('Provider returned no text (refusal, safety filter or token cap). '+network.redact(json.dumps(body)[:2500],[s.get('api_key','')]))
    if truncated and task!='ping':
        raise ValueError('Provider hit the completion-token cap. Request fewer candidates or shorter entries; incomplete output was not cached.')
    # Cache only completed, valid structured responses for structured tasks.
    if task in ('design','database'):
        parse_json(text)
    # Force Regenerate bypasses reading, then refreshes the exact-request cache.
    if task!='ping':cache.put(key,{'text':text})
    return AIText(text,usage={'prompt':p,'completion':c})

def fetch_models(settings):
    s={**DEFAULT_SETTINGS,**settings};s['model']=s.get('model') or '__model_discovery__';protocol,base,_=normalize(s)
    key=s.get('api_key','');headers={}
    if protocol=='gemini':url=base+'/models?key='+quote(key,safe='')
    else:
        url=base+'/models'
        if protocol=='anthropic':headers={'x-api-key':key,'anthropic-version':'2023-06-01'}
        elif key:headers={'Authorization':'Bearer '+key}
    headers.update({k:v for k,v in (s.get('custom_headers') or {}).items() if k.lower() not in ('authorization','x-api-key','x-goog-api-key')})
    body=_call(url,headers,s)
    rows=body.get('models',[]) if protocol=='gemini' else body.get('data',[])
    return sorted({r.get('id') or r.get('name','').removeprefix('models/') for r in rows if r.get('id') or r.get('name')})

def test_connection(settings):
    start=time.monotonic()
    try:
        chat([{'role':'user','content':'Say OK'}],{**settings,'enabled':True},task='ping',use_cache=False)
        return True,f'Connection OK · {time.monotonic()-start:.2f} s (five-token ping)'
    except Exception as exc:return False,str(exc)

def parse_json(text):
    text=text.strip()
    if text.startswith('```'):text=text.split('\n',1)[1].rsplit('```',1)[0]
    obj=json.loads(text)
    if not isinstance(obj,dict):raise ValueError('AI response must be a JSON object.')
    return obj
