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
# Independent live upgrade probes; built-in fallback is explicitly NOT counted as PubChem success.
from drugdesign import compounds,agent
try:
    record=compounds.resolve('TXA',online=True)
    report['txa']={k:record[k] for k in ('name','smiles','properties','source','offline','errors')}
    if record['offline']:report['errors']['PubChem TXA']='Only offline fallback available; not a live identity success.'
except Exception as exc:report['errors']['PubChem TXA']=str(exc)
for name,fn,query in [('UniProt',agent.uniprot,'gene_exact:EGFR AND organism_id:9606'),('RCSB PDB',agent.rcsb,'EGFR')]:
    try:
        rows=fn(query);report['backends'][name]=rows
        if not rows:report['errors'][name]='No results returned.'
    except Exception as exc:report['errors'][name]=str(exc)
report['authenticated_model_test']='NOT RUN — no commercial model credentials supplied.'
scientific=report['backends'].get('PubMed',[])+report['backends'].get('Europe PMC',[])
report['upgrade_tools_success']=bool(report.get('txa') and not report['txa']['offline'] and report['backends'].get('UniProt') and report['backends'].get('RCSB PDB'))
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
