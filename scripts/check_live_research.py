"""Network acceptance probe: real sources only, no AI key or fixture fallback."""
import json,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from drugdesign import literature
from drugdesign.token_engine import compact
report={'query':'CXCR4 peptide ligand','backends':{},'errors':{}}
for name,fn in [('PubMed',literature.pubmed),('Europe PMC',literature.europe_pmc),('Zero-key Web (DuckDuckGo/Bing RSS)',lambda q:literature.web_search(q,{'web_provider':'duckduckgo'}))]:
    try:
        rows=fn(report['query']);report['backends'][name]=rows
        if not rows:report['errors'][name]='No results returned.'
    except Exception as exc:report['errors'][name]=str(exc)
try:
    report['pubchem_ethanol_identity']=literature.chemical_identity('ethanol','CCO')
except Exception as exc:report['errors']['PubChem']=str(exc)
scientific=report['backends'].get('PubMed',[])+report['backends'].get('Europe PMC',[])
report['scientific_sources_retrieved']=len(scientific)
report['success']=any(r['id'].startswith('PMID:') for r in scientific)
r=literature.SearchResult(report['query'],scientific[:5],[])
report['prompt_excerpt_bytes']=len(compact(r.context()).encode())
Path('artifacts').mkdir(exist_ok=True)
Path('artifacts/live-research.json').write_text(json.dumps(report,indent=2,ensure_ascii=False),'utf-8')
print(json.dumps(report,ensure_ascii=False))
if not report['success']:
    print('::warning::Live literature acceptance failed: no PMID-bearing sources. See live-research.json; no fallback evidence was invented.')
    sys.exit(1)
