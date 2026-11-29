"""Deterministic HTTP protocol, backoff and diagnostics regressions (no paid credentials)."""
import json,threading,time
from datetime import datetime,timezone,timedelta
from email.utils import format_datetime
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import pytest
from drugdesign import ai_client as ai,network
from drugdesign.token_engine import ResponseCache,UsageLedger

@pytest.fixture
def server():
    seen=[];statuses=[]
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args):pass
        def do_POST(self):
            payload=json.loads(self.rfile.read(int(self.headers['Content-Length'])))
            seen.append((self.path,dict(self.headers),payload,time.monotonic()))
            status=statuses.pop(0) if statuses else 200
            self.send_response(status);self.send_header('Retry-After','0');self.end_headers()
            if status!=200:body={'error':{'code':status,'message':'fixture failure KEY-SECRET'}}
            elif ':generateContent' in self.path:body={'candidates':[{'content':{'parts':[{'text':'OK'}]}}], 'usageMetadata':{'promptTokenCount':7,'candidatesTokenCount':2,'thoughtsTokenCount':3}}
            elif self.path.endswith('/messages'):body={'content':[{'type':'text','text':'OK'}],'usage':{'input_tokens':7,'output_tokens':2}}
            else:body={'choices':[{'message':{'content':'OK'}}],'usage':{'prompt_tokens':7,'completion_tokens':2}}
            self.wfile.write(json.dumps(body).encode())
    http=ThreadingHTTPServer(('127.0.0.1',0),Handler);thread=threading.Thread(target=http.serve_forever,daemon=True);thread.start()
    yield f'http://127.0.0.1:{http.server_port}',seen,statuses
    http.shutdown();http.server_close();thread.join()

def settings(base,**kw):return {**ai.DEFAULT_SETTINGS,'enabled':True,'base_url':base,'api_key':'KEY-SECRET','model':'fixture','cooldown_seconds':0,'use_cache':False,**kw}

@pytest.mark.parametrize('provider,path,model,ending',[
    ('gemini','/v1beta/','models/models/gemini-test','/v1beta/models/gemini-test:generateContent?key=KEY-SECRET'),
    ('gemini','/v1beta/models/gemini-test:generateContent','models/gemini-test','/v1beta/models/gemini-test:generateContent?key=KEY-SECRET'),
    ('gemini','/v1beta/openai/','models/gemini-test','/v1beta/openai/chat/completions'),
    ('custom','/v1/chat/completions/','custom/model','/v1/chat/completions'),
    ('anthropic','/v1/messages/','claude-test','/v1/messages'),
])
def test_normalized_ping(server,provider,path,model,ending):
    base,seen,_=server
    ok,detail=ai.test_connection(settings(base+path,provider=provider,model=model))
    assert ok,detail
    url,headers,payload,_=seen[0];assert url==ending
    if ':generateContent' in ending:
        assert 'Authorization' not in headers and 'x-api-key' not in headers
        assert payload['generationConfig']['maxOutputTokens']==5
        assert payload['contents'][0]['parts'][0]['text']=='Say OK'
    elif provider=='anthropic':assert payload['max_tokens']==5 and headers['x-api-key']=='KEY-SECRET'
    else:
        assert payload['max_tokens']==5 and payload['messages']==[{'role':'user','content':'Say OK'}]
        assert headers['Authorization']=='Bearer KEY-SECRET'
        if provider=='gemini':assert payload['model']=='gemini-test'


def test_429_503_retry_and_raw_diagnostics(server,monkeypatch):
    base,seen,statuses=server;statuses.extend([429,503,200])
    delays=[];monkeypatch.setattr(network,'retry_delay',lambda header,attempt:delays.append((header,attempt)) or 0)
    assert ai.chat([{'role':'user','content':'test'}],settings(base+'/v1'))=='OK'
    assert len(seen)==3 and delays==[('0',0),('0',1)]
    statuses.extend([429]*4)
    with pytest.raises(network.NetworkError) as info:ai.chat([{'role':'user','content':'test'}],settings(base+'/v1'))
    assert info.value.attempts==4 and info.value.status==429
    assert 'fixture failure' in str(info.value) and 'KEY-SECRET' not in str(info.value)


def test_404_not_retried(server):
    base,seen,statuses=server;statuses.append(404)
    with pytest.raises(network.NetworkError) as info:ai.chat([{'role':'user','content':'test'}],settings(base+'/v1'))
    assert len(seen)==1 and 'HTTP 404' in str(info.value) and '/v1/chat/completions' in str(info.value)


def test_retry_after_and_jitter():
    assert network.retry_delay('10',0)>=10
    assert 4<=network.retry_delay(None,2)<=4.5
    future=format_datetime(datetime.now(timezone.utc)+timedelta(seconds=30))
    assert network.retry_delay(future,0)>28


def test_retry_after_over_budget(server,monkeypatch):
    base,seen,statuses=server;statuses.append(503)
    monkeypatch.setattr(network,'retry_delay',lambda *args:121)
    with pytest.raises(network.NetworkError,match='No early retry'):ai.chat([{'role':'user','content':'test'}],settings(base+'/v1'))
    assert len(seen)==1


def test_native_url_and_body_secret_redaction(server):
    base,seen,statuses=server;statuses.append(404)
    with pytest.raises(network.NetworkError) as info:
        ai.chat([{'role':'user','content':'test'}],settings(base+'/v1beta',provider='gemini'))
    assert 'KEY-SECRET' not in str(info.value) and 'MASKED' in str(info.value)


def test_serialized_cooldown(server):
    from concurrent.futures import ThreadPoolExecutor
    base,seen,_=server
    s=settings(base+'/v1',cooldown_seconds=.06)
    with ThreadPoolExecutor(max_workers=2) as pool:list(pool.map(lambda _:ai.chat([{'role':'user','content':'x'}],s),range(2)))
    assert seen[1][3]-seen[0][3]>=.045


def test_cache_force_and_usage(server,tmp_path,monkeypatch):
    base,seen,_=server;cache=ResponseCache(tmp_path/'cache.sqlite3')
    monkeypatch.setattr(ai,'ResponseCache',lambda:cache)
    ledger=UsageLedger();monkeypatch.setattr(ai,'USAGE',ledger)
    s=settings(base+'/v1',use_cache=True);messages=[{'role':'user','content':'x'}]
    first=ai.chat(messages,s);second=ai.chat(messages,s)
    assert not first.cached and second.cached and len(seen)==1
    assert first.usage=={'prompt':7,'completion':2} and ledger.prompt+ledger.completion==9
    ai.chat(messages,s,use_cache=False);assert len(seen)==2 and ledger.prompt+ledger.completion==18
    s['model']='different-model';ai.chat(messages,s);assert len(seen)==3


def test_unknown_usage_not_fabricated():
    ledger=UsageLedger();ledger.record();assert ledger.unknown==1 and ledger.prompt==0
    assert 'unreported' in ledger.label() and 'Prompt —' in ledger.label()


def test_system_proxy_support(monkeypatch):
    import requests
    original=requests.Session
    seen=[]
    class CheckSession(original):
        def request(self,*args,**kwargs):
            seen.append(self.trust_env)
            assert kwargs['allow_redirects'] is False
            raise requests.ConnectionError('fixture offline')
    monkeypatch.setattr(network.requests,'Session',CheckSession)
    with pytest.raises(network.NetworkError):network.request('https://example.test',cooldown=0)
    assert seen==[True]


def test_protein_scope_uses_actual_transport(server):
    base,seen,_=server
    body=network.request_json(base+'/protein',payload={},scope='protein',cooldown=0,retries=0)
    assert body['choices'][0]['message']['content']=='OK' and seen[0][0]=='/protein'
