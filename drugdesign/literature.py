"""Live, provenance-bearing scientific search. Retrieved text is untrusted data, not instructions."""
from __future__ import annotations
from dataclasses import dataclass, asdict
from html.parser import HTMLParser
import re
import xml.etree.ElementTree as ET
from urllib.parse import urlencode, unquote, urlparse, parse_qs, quote
from concurrent.futures import ThreadPoolExecutor
from .network import request, request_json
from .token_engine import ResponseCache,cache_key,compact,clip

@dataclass
class Source:
    id: str
    title: str
    url: str
    abstract: str
    backend: str

def key_excerpt(text,query):
    """Rank real abstract sentences, preferring binding/results/stability details; never paraphrase."""
    sentences=re.split(r'(?<=[.!?])\s+',re.sub('<[^>]+>',' ',text))
    terms={w.lower() for w in re.findall(r'[A-Za-z0-9-]{4,}',query)}
    def score(sentence):
        lower=sentence.lower()
        return sum(t in lower for t in terms)+2*sum(t in lower for t in ('affinity','binding','cycl','stabil','result','antagon','pharmacophore'))
    ranked=sorted(enumerate(sentences),key=lambda pair:score(pair[1]),reverse=True)[:2]
    return clip(' '.join(text for _,text in sorted(ranked)),290)

@dataclass
class SearchResult:
    query: str
    sources: list
    errors: list
    cached: bool=False
    def context(self):
        # English biomedical excerpts ~600–800 tokens; hard 2800 UTF-8-byte ceiling.
        rows=[]
        for source in self.sources[:5]:
            row={'id':source['id'],'title':clip(source['title'],115),'finding':key_excerpt(source['abstract'],self.query)}
            motifs=re.findall(r'c\([A-Za-z-]{3,60}\)|\b[ACDEFGHIKLMNPQRSTVWY]{5,30}\b',source['abstract'])
            if motifs:row['motifs']=clip(';'.join(dict.fromkeys(motifs)),80)
            rows.append(row)
        while rows and len(compact(rows).encode())>2800:
            if len(rows[-1]['finding'])>50:rows[-1]['finding']=clip(rows[-1]['finding'],len(rows[-1]['finding'])-40)
            else:rows.pop()
        return rows

def pubmed(query):
    base='https://eutils.ncbi.nlm.nih.gov/entrez/eutils/'
    ids=request_json(base+'esearch.fcgi?'+urlencode({'db':'pubmed','term':query,'retmax':3,'retmode':'json','sort':'relevance'}),
                     scope='pubmed',cooldown=.4,timeout=15,retries=1)['esearchresult']['idlist']
    if not ids:return []
    xml=request(base+'efetch.fcgi?'+urlencode({'db':'pubmed','id':','.join(ids),'retmode':'xml'}),scope='pubmed',cooldown=.4,timeout=15,retries=1)
    root=ET.fromstring(xml)
    sources=[]
    for article in root.findall('.//PubmedArticle'):
        pmid=article.findtext('.//MedlineCitation/PMID')
        title=''.join(article.find('.//ArticleTitle').itertext()) if article.find('.//ArticleTitle') is not None else ''
        abstract=' '.join(''.join(node.itertext()) for node in article.findall('.//Abstract/AbstractText'))
        if pmid and title:sources.append(asdict(Source('PMID:'+pmid,title,'https://pubmed.ncbi.nlm.nih.gov/'+pmid+'/',abstract,'PubMed')))
    return sources

def europe_pmc(query):
    body=request_json('https://www.ebi.ac.uk/europepmc/webservices/rest/search?'+urlencode(
        {'query':query,'format':'json','resultType':'core','pageSize':5}),scope='europepmc',cooldown=.4,timeout=15,retries=1)
    results=[]
    for row in body.get('resultList',{}).get('result',[]):
        if not row.get('title'):continue
        pmid=row.get('pmid');identifier='PMID:'+pmid if pmid else row.get('source','')+':'+row.get('id','')
        if not pmid and row.get('source') not in ('MED','PMC'):continue # no patents/preprint claims as peer review
        abstract=re.sub('<[^>]+>',' ',row.get('abstractText',''))
        url='https://pubmed.ncbi.nlm.nih.gov/'+pmid+'/' if pmid else 'https://europepmc.org/article/'+row.get('source','MED')+'/'+row['id']
        results.append(asdict(Source(identifier,row['title'],url,abstract,'Europe PMC')))
    return results

class _DDG(HTMLParser):
    def __init__(self):
        super().__init__();self.rows=[];self.capture=None
    def handle_starttag(self,tag,attrs):
        attrs=dict(attrs)
        if tag=='a' and 'result__a' in attrs.get('class',''):
            url=attrs.get('href','')
            if url.startswith('//'):url='https:'+url
            if 'duckduckgo.com/l/' in url:url=parse_qs(urlparse(url).query).get('uddg',[url])[0]
            if url.startswith('https://'):
                self.capture={'url':url,'title':''};self.rows.append(self.capture)
    def handle_data(self,data):
        if self.capture is not None:self.capture['title']+=data
    def handle_endtag(self,tag):
        if tag=='a':self.capture=None

def web_search(query,settings):
    provider=settings.get('web_provider','duckduckgo');key=settings.get('web_api_key','')
    if provider=='none':return []
    headers={};payload=None;used_backend=provider
    if provider=='tavily':
        if not key:raise ValueError('Tavily search requires a key; choose DuckDuckGo for zero-key web search.')
        url='https://api.tavily.com/search';payload={'api_key':key,'query':query,'max_results':3,'include_answer':False}
        body=request_json(url,payload=payload,scope='web',timeout=15,retries=1,secrets=[key]);rows=body.get('results',[])
    elif provider=='serper':
        if not key:raise ValueError('Serper search requires a key.')
        body=request_json('https://google.serper.dev/search',payload={'q':query,'num':3},headers={'X-API-KEY':key},scope='web',timeout=15,retries=1,secrets=[key]);rows=body.get('organic',[])
    elif provider=='brave':
        if not key:raise ValueError('Brave search requires a key.')
        body=request_json('https://api.search.brave.com/res/v1/web/search?'+urlencode({'q':query,'count':3}),headers={'X-Subscription-Token':key},scope='web',timeout=15,retries=1,secrets=[key]);rows=body.get('web',{}).get('results',[])
    else:
        html=request('https://html.duckduckgo.com/html/?'+urlencode({'q':query}),headers={'User-Agent':'DrugDesign/3.0 scientific reference lookup'},scope='web',timeout=15,retries=1,max_bytes=1_000_000)
        parser=_DDG();parser.feed(html);rows=parser.rows
        if not rows:
            # DDG frequently presents cloud/VPN bot challenges; retain a zero-key web path.
            rss=request('https://www.bing.com/search?'+urlencode({'q':query,'format':'rss'}),
                        scope='web',timeout=15,retries=1,max_bytes=1_000_000)
            root=ET.fromstring(rss)
            rows=[{'title':n.findtext('title',''),'url':n.findtext('link',''),
                   'snippet':re.sub('<[^>]+>',' ',n.findtext('description',''))}
                  for n in root.findall('.//item')[:3]]
            used_backend='bing-rss (DuckDuckGo fallback)'
            if not rows:raise ValueError('Both DuckDuckGo and Bing RSS returned no results/challenges. Use a keyed web provider or literature search.')
    results=[]
    for row in rows[:3]:
        url=row.get('url') or row.get('link','')
        if not url.startswith('https://'):continue
        results.append(asdict(Source('WEB:'+str(len(results)+1),row.get('title',''),url,row.get('content') or row.get('snippet') or row.get('description',''),'Web / '+used_backend)))
    return results

def search(query,settings=None,*,use_cache=True,include_web=True):
    from .ai_client import load_settings
    s=load_settings() if settings is None else settings
    query=clip(query,260)
    if not query:raise ValueError('Enter a literature query.')
    key=cache_key({'search_v':3,'q':query,'web':s.get('web_provider','duckduckgo') if include_web else 'none'})
    cache=ResponseCache()
    if use_cache:
        found=cache.get(key,max_age=86400)
        if found:return SearchResult(**found,cached=True)
    errors=[];results=[]
    jobs=[('PubMed',lambda:pubmed(query)),('Europe PMC',lambda:europe_pmc(query))]
    if include_web:jobs.append(('Web',lambda:web_search(query,s)))
    with ThreadPoolExecutor(max_workers=3) as pool:
        futures=[(name,pool.submit(fn)) for name,fn in jobs]
        for name,future in futures:
            try:results.extend(future.result())
            except Exception as exc:errors.append(name+': '+str(exc))
    seen=set();dedup=[]
    # Prefer abstracts over metadata-only entries sharing a PMID.
    terms={t.lower() for t in re.findall(r'[A-Za-z0-9-]{3,}',query)}-{'the','and','for','with'}
    def relevance(row):
        title=row['title'].lower();abstract=row['abstract'].lower()
        score=sum(3*(term in title)+(term in abstract) for term in terms)
        return (-score,not bool(row['abstract']))
    results.sort(key=relevance)
    for row in results:
        if row['id'] in seen:continue
        seen.add(row['id']);dedup.append(row)
    scientific=[r for r in dedup if not r['id'].startswith('WEB:')]
    web=[r for r in dedup if r['id'].startswith('WEB:')]
    selected=scientific[:4]+web[:1] if scientific else web[:5]
    result=SearchResult(query,selected,errors)
    if selected:cache.put(key,dict(query=query,sources=selected,errors=errors))
    return result

def verify_source_ids(references,sources):
    """Resolve exact retrieved source IDs; never let an AI-invented PMID masquerade as fetched evidence."""
    allowed={r['id']:r for r in sources}
    if not isinstance(references,list) or not references or any(r not in allowed for r in references):
        raise ValueError('Every citation must be an exact ID from the retrieved sources.')
    return [allowed[r] for r in references]

def chemical_identity(name,smiles):
    """Independent PubChem name lookup + RDKit identity comparison. No guesswork if unavailable."""
    from rdkit import Chem
    mol=Chem.MolFromSmiles(smiles)
    if mol is None:raise ValueError('RDKit rejected proposed SMILES.')
    body=request_json('https://pubchem.ncbi.nlm.nih.gov/rest/pug/compound/name/'+quote(name,safe='')+'/property/IsomericSMILES/JSON',
                      scope='chemical',cooldown=.4,timeout=15,retries=1)
    rows=body.get('PropertyTable',{}).get('Properties',[])
    canonical=Chem.MolToSmiles(mol,isomericSmiles=True)
    for row in rows:
        other=Chem.MolFromSmiles(row.get('SMILES') or row.get('IsomericSMILES') or row.get('ConnectivitySMILES',''))
        if other is not None and Chem.MolToSmiles(other,isomericSmiles=True)==canonical:
            return 'https://pubchem.ncbi.nlm.nih.gov/compound/'+str(row['CID'])
    raise ValueError('Proposed SMILES does not match the PubChem name identity. No verified insertion permitted; use manual review/CRUD if no public record exists.')
