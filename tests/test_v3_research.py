"""Explicit search fixtures verify compact provenance flow; never production fallback data."""
import json
from dataclasses import asdict
import pytest
from drugdesign import literature,research,ai_client
from drugdesign.engine import DesignRequest,DesignEngine,compact_context,check_originality
from drugdesign.token_engine import compact,trim_history,bound_messages,ResponseCache

SOURCE={'id':'PMID:12345','title':'TEST fixture receptor peptide study','url':'https://pubmed.ncbi.nlm.nih.gov/12345/','abstract':'TEST excerpt, not scientific evidence. '*30,'backend':'PubMed'}


def test_context_minimal_slice(db,monkeypatch):
    monkeypatch.setattr(db,'list_rows',lambda *args:pytest.fail('Full table dump forbidden'))
    req=DesignRequest('Breast Cancer','Triple-Negative (TNBC)',target='CXCR4')
    context=compact_context(db,req)
    assert len(context['targets'])<=3 and all(t['receptor']=='CXCR4' for t in context['targets'])
    assert len(context['linkers'])<=4 and len(context['chelators'])<=4
    assert 'smiles' not in compact(context) and len(compact(context).encode())<5000


def test_evidence_budget_and_dedup(monkeypatch,tmp_path):
    monkeypatch.setattr(literature,'ResponseCache',lambda:ResponseCache(tmp_path/'cache.db'))
    monkeypatch.setattr(literature,'pubmed',lambda q:[SOURCE])
    monkeypatch.setattr(literature,'europe_pmc',lambda q:[SOURCE])
    def fail(*args):raise ValueError('fixture web blocked')
    monkeypatch.setattr(literature,'web_search',fail)
    r=literature.search('TEST',{},use_cache=False)
    assert len(r.sources)==1 and r.errors and r.sources[0]['id']=='PMID:12345'
    many=literature.SearchResult('TEST',[{**SOURCE,'id':str(i)} for i in range(5)],[])
    assert len(compact(many.context()).encode())<=2800
    assert literature.search('TEST',{}).cached


def test_history_bounded_extractively():
    history=[]
    for i in range(30):history.extend([{'role':'user','content':f'intent{i}'},{'role':'assistant','content':'answer '*1000}])
    recent,summary=trim_history(history)
    assert len(recent)==8 and 'intent26' in recent[0]['content']
    assert len(summary)<=460 and 'Earlier user intents:' in summary
    assert all(len(m['content'])<=2000 for m in recent)
    with pytest.raises(ValueError,match='No request|no request'):bound_messages([{'role':'user','content':'x'*21000}])


def test_cache_has_no_plaintext_prompts(tmp_path):
    cache=ResponseCache(tmp_path/'cache.db');cache.put('hash',{'text':'test answer'})
    assert cache.get('hash')['text']=='test answer';cache.clear();assert cache.get('hash') is None


def test_retrieved_citations_reject_invented_ids():
    with pytest.raises(ValueError):literature.verify_source_ids(['PMID:99999'],[SOURCE])
    assert literature.verify_source_ids(['PMID:12345'],[SOURCE])[0]['title']==SOURCE['title']


def test_unchanged_scaffold_rejected(proposal):
    row={**proposal,'peptide_sequence':'c(RGDfK)','parent_sequence':'c(RGDfK)'}
    with pytest.raises(ValueError,match='Unchanged'):check_originality(row,[])
    row={**proposal,'peptide_sequence':'T140','parent_sequence':'T140'}
    with pytest.raises(ValueError):check_originality(row,[])


def test_research_first_design(db,proposal,monkeypatch):
    calls=[]
    def find(*args,**kwargs):calls.append('search');return literature.SearchResult('TEST',[SOURCE],[])
    def chat(messages,*args,**kwargs):
        calls.append('AI');assert 'PMID:12345' in compact(messages)
        return json.dumps({'candidates':[{**proposal,'references':['PMID:12345']}],'errors':[]})
    monkeypatch.setattr(literature,'search',find);monkeypatch.setattr(ai_client,'chat',chat)
    req=DesignRequest('Breast Cancer','Triple-Negative (TNBC)',target='CXCR4',construct='Bare Peptide Only',n_candidates=1)
    result=DesignEngine(db).design(req,{**ai_client.DEFAULT_SETTINGS,'enabled':True,'api_key':'TEST'})
    assert calls==['search','AI'] and len(result['candidates'])==1
    assert 'Retrieved evidence' in result['candidates'][0].rationale


def test_search_failure_stops_design(db,monkeypatch):
    monkeypatch.setattr(literature,'search',lambda *a,**kw:literature.SearchResult('TEST',[],['offline']))
    monkeypatch.setattr(ai_client,'chat',lambda *a,**kw:pytest.fail('Must not bill without evidence'))
    with pytest.raises(ValueError,match='Research-first'):
        DesignEngine(db).design(DesignRequest('Breast Cancer','TNBC'),{**ai_client.DEFAULT_SETTINGS,'enabled':True,'api_key':'TEST'})


def test_database_requires_independent_identity(monkeypatch):
    monkeypatch.setattr(literature,'search',lambda *a,**kw:literature.SearchResult('TEST',[SOURCE],[]))
    body={'answer':'TEST only','table':'small_molecules','entries':[{'row':{'name':'TEST','smiles':'CCO','notes':'TEST'},'refs':['PMID:12345']}]}
    monkeypatch.setattr(ai_client,'chat',lambda *a,**kw:json.dumps(body))
    def mismatch(*args):raise ValueError('identity mismatch')
    monkeypatch.setattr(literature,'chemical_identity',mismatch)
    result=research.database_chat('add TEST','small_molecules',[], '',{})
    assert result.payload is None and any('identity mismatch' in e for e in result.errors)
    monkeypatch.setattr(literature,'chemical_identity',lambda *args:'https://pubchem.ncbi.nlm.nih.gov/compound/702')
    result=research.database_chat('add TEST','small_molecules',[], '',{})
    assert 'PubChem identity matched' in result.payload['entries'][0]['notes']


def test_database_toggle_cannot_bypass_provenance(monkeypatch):
    monkeypatch.setattr(ai_client,'chat',lambda *a,**kw:json.dumps({'table':'receptors','entries':[{'row':{'name':'TEST'}}]}))
    with pytest.raises(ValueError,match='requires Web'):research.database_chat('add TEST','receptors',[], '',{},search_enabled=False)


def test_pubmed_real_xml_parser(monkeypatch):
    monkeypatch.setattr(literature,'request_json',lambda *a,**kw:{'esearchresult':{'idlist':['12345']}})
    monkeypatch.setattr(literature,'request',lambda *a,**kw:'<PubmedArticleSet><PubmedArticle><MedlineCitation><PMID>12345</PMID><Article><ArticleTitle>Test <i>title</i></ArticleTitle><Abstract><AbstractText>Findings</AbstractText></Abstract></Article></MedlineCitation></PubmedArticle></PubmedArticleSet>')
    rows=literature.pubmed('TEST');assert rows[0]['id']=='PMID:12345' and rows[0]['title']=='Test title'


def test_extractive_key_findings_and_motifs():
    text='Background discusses many things. Results: CXCR4 binding affinity improved for RRRRR. Funding was provided.'
    excerpt=literature.key_excerpt(text,'CXCR4 peptide')
    assert 'CXCR4 binding affinity' in excerpt and 'RRRRR' in excerpt
    context=literature.SearchResult('CXCR4',[{**SOURCE,'abstract':text}],[]).context()
    assert context[0]['motifs']=='RRRRR'


def test_zero_key_web_fallback(monkeypatch):
    def page(url,**kwargs):
        if 'duckduckgo' in url:return '<html>Bot challenge fixture</html>'
        return '<rss><channel><item><title>TEST scientific source</title><link>https://example.org/paper</link><description>Fixture snippet</description></item></channel></rss>'
    monkeypatch.setattr(literature,'request',page)
    rows=literature.web_search('TEST',{'web_provider':'duckduckgo'})
    assert len(rows)==1 and 'bing-rss' in rows[0]['backend']
    assert rows[0]['abstract']=='Fixture snippet'


def test_search_title_relevance_ranking(monkeypatch,tmp_path):
    monkeypatch.setattr(literature,'ResponseCache',lambda:ResponseCache(tmp_path/'cache.db'))
    monkeypatch.setattr(literature,'pubmed',lambda q:[{**SOURCE,'id':'PMID:1','title':'Ocular biomarkers','abstract':'CXCR4 mentioned once'}])
    monkeypatch.setattr(literature,'europe_pmc',lambda q:[{**SOURCE,'id':'PMID:2','title':'CXCR4 peptide ligand optimization','abstract':'Binding and sequence design'}])
    rows=literature.search('CXCR4 peptide ligand',{},use_cache=False,include_web=False).sources
    assert rows[0]['id']=='PMID:2'
