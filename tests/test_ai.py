"""Real local HTTP transport tests with explicit protocol-fixture server."""
import json,threading
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import pytest
from drugdesign import ai_client as ai

@pytest.fixture
def endpoint():
    seen=[]
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*a):pass
        def do_GET(self):
            self.send_response(200);self.end_headers();self.wfile.write(b'{"data":[{"id":"fixture-model"}]}')
        def do_POST(self):
            obj=json.loads(self.rfile.read(int(self.headers['Content-Length'])))
            seen.append((self.path,dict(self.headers),obj))
            if self.path=='/v1/messages':body={'content':[{'type':'text','text':'OK'}]}
            elif ':generateContent' in self.path:body={'candidates':[{'content':{'parts':[{'text':'OK'}]}}]}
            else:body={'choices':[{'message':{'content':'OK'}}]}
            self.send_response(200);self.end_headers();self.wfile.write(json.dumps(body).encode())
    srv=ThreadingHTTPServer(('127.0.0.1',0),Handler);thread=threading.Thread(target=srv.serve_forever,daemon=True);thread.start()
    yield f'http://127.0.0.1:{srv.server_port}/v1',seen
    srv.shutdown();srv.server_close();thread.join()

@pytest.mark.parametrize('provider',['custom','ollama','openai','anthropic','gemini'])
def test_protocols(endpoint,provider):
    base,seen=endpoint
    s={**ai.DEFAULT_SETTINGS,'enabled':True,'base_url':base,'provider':provider,'model':'fixture-model','api_key':'fixture','custom_headers':{'X-Test':'present'},'cooldown_seconds':0,'use_cache':False}
    assert ai.chat([{'role':'system','content':'test'},{'role':'user','content':'ping'}],s)=='OK'
    assert seen[0][1]['X-Test']=='present'
    assert seen[0][2]
    if provider not in ('anthropic','gemini'):assert ai.fetch_models(s)==['fixture-model']
    assert ai.test_connection(s)[0]

def test_remote_http_rejected():
    assert not ai.configured({**ai.DEFAULT_SETTINGS,'enabled':True,'base_url':'http://example.com/v1','api_key':'test'})

def test_headers_rejected():
    with pytest.raises(ValueError):ai._validate({**ai.DEFAULT_SETTINGS,'custom_headers':{'X-Key':'bad\r\nheader'}})

def test_preset_coverage():
    assert len(ai.PROVIDER_DEFAULTS)==14

def test_secure_persistence(tmp_path,monkeypatch):
    monkeypatch.setattr(ai,'settings_path',lambda:tmp_path/'settings.json')
    s={**ai.DEFAULT_SETTINGS,'api_key':'DO-NOT-STORE-PLAINTEXT','custom_headers':{'X-Secret':'HEADER-SECRET'}}
    ai.save_settings(s)
    raw=(tmp_path/'settings.json').read_text()
    assert s['api_key'] not in raw and 'HEADER-SECRET' not in raw
    assert ai.load_settings()['api_key']==s['api_key']

def test_strict_json():
    assert ai.parse_json('```json\n{"candidates":[]}\n```')=={'candidates':[]}
    with pytest.raises(ValueError):ai.parse_json('[]')
