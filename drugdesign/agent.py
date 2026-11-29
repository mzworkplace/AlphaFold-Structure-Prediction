"""Bounded tool-using research agent. Four autonomous tool steps, compact untrusted output."""
import json,re
from urllib.parse import quote
from . import ai_client,literature,compounds
from .network import request_json
from .token_engine import USAGE,compact,clip

TOOLS=('literature','pubchem','uniprot','rcsb','local_db','rdkit','biopython')

def uniprot(query):
    body=request_json('https://rest.uniprot.org/uniprotkb/search?query='+quote(query,safe='')+'&format=json&size=2',scope='protein',timeout=12,retries=0)
    rows=[]
    for r in body.get('results',[])[:2]:
        accession=r['primaryAccession'];features=r.get('features',[])
        rows.append(dict(id='UniProt:'+accession,title=r.get('uniProtkbId',accession),url='https://www.uniprot.org/uniprotkb/'+accession,
            abstract=clip(compact({'sequence':r.get('sequence',{}),'domains':[f for f in features if f.get('type') in ('Domain','Region','Binding site')][:4]}),1000),backend='UniProt'))
    return rows

def rcsb(query):
    payload={'query':{'type':'terminal','service':'full_text','parameters':{'value':query}},'return_type':'entry','request_options':{'paginate':{'start':0,'rows':3}}}
    body=request_json('https://search.rcsb.org/rcsbsearch/v2/query',payload=payload,scope='protein',timeout=12,retries=0)
    rows=[]
    for r in body.get('result_set',[])[:3]:
        pid=r['identifier'];detail=request_json('https://data.rcsb.org/rest/v1/core/entry/'+quote(pid,safe=''),scope='protein',timeout=8,retries=0)
        rows.append(dict(id='PDB:'+pid,title=detail.get('struct',{}).get('title',pid),url='https://www.rcsb.org/structure/'+pid,abstract=clip(compact(detail.get('rcsb_entry_info',{})),300),backend='RCSB PDB'))
    return rows

def local_db(path,query):
    """Fixed parameterized read-only query, never execute model-supplied SQL."""
    import sqlite3
    from pathlib import Path
    db=sqlite3.connect(Path(path).resolve().as_uri()+'?mode=ro',uri=True)
    db.row_factory=sqlite3.Row
    try:
        q='%'+query[:80]+'%'
        rows=[]
        for table in ('linkers','chelators','receptors','small_molecules'):
            rows.extend({'table':table,'name':r['name'],'notes':clip(r['notes'] or '',200)} for r in db.execute('SELECT name,notes FROM '+table+' WHERE name LIKE ? LIMIT 2',(q,)))
        return rows[:5]
    finally:db.close()

def execute(tool,query,settings,use_cache,path=None):
    if tool=='literature':
        USAGE.note('Searching PubMed / Europe PMC / Web…')
        result=literature.search(query,settings,use_cache=use_cache)
        return result.context(),result.sources,result.errors
    if tool=='pubchem':
        r=compounds.resolve(compounds.requested_name(query),online=True)
        return {k:v for k,v in r.items() if k!='errors'},[r['source']],r['errors']
    if tool in ('uniprot','rcsb'):
        USAGE.note('Querying '+('UniProt sequences / domains…' if tool=='uniprot' else 'RCSB PDB structures…'))
        rows=uniprot(query) if tool=='uniprot' else rcsb(query)
        return rows,rows,[]
    if tool=='local_db':
        USAGE.note('Querying local SQLite database…')
        return local_db(path,query) if path else [],[],[]
    if tool=='rdkit':
        from .descriptors import rdkit_smiles_descriptors
        USAGE.note('Validating RDKit…')
        return rdkit_smiles_descriptors(query),[],[]
    if tool=='biopython':
        from .peptide_builder import verify_peptide
        USAGE.note('Calculating peptide descriptors / Biopython…')
        return verify_peptide(query)['descriptors'],[],[]
    raise ValueError('Unknown research tool.')

def research(question,settings,*,use_cache=True,path=None,enabled=True,max_steps=4):
    """One compact model plan, at most four tools, then caller synthesizes. No local sequence generation."""
    if not enabled:return dict(snippets=[],sources=[],errors=[],steps=0)
    system=('Plan research tools for the request. Return JSON {"tools":[{"tool":"...","query":"..."}]}, max 4. '
            'Tools: literature (PubMed/EuropePMC/web), pubchem (compound name/abbreviation), uniprot (protein sequence/domains), '
            'rcsb (PDB structures), local_db (name lookup in SQLite), rdkit (SMILES descriptors), biopython (peptide notation). '
            'Queries must be short English scientific terms except exact SMILES/peptide notation. Include literature for design. '
            'Use UniProt/RCSB for protein target context. Tools cannot write database; proposals require human approval.')
    USAGE.note('Planning research tools · maximum four steps…')
    errors=[];plan=[]
    try:
        text=ai_client.chat([{'role':'system','content':system},{'role':'user','content':clip(question,1200)}],settings,task='plan',use_cache=use_cache)
        plan=ai_client.parse_json(text).get('tools',[])
    except Exception as exc:errors.append('Tool planner unavailable: '+str(exc))
    if not isinstance(plan,list):plan=[]
    if not plan:plan=[{'tool':'literature','query':clip(question,230)}]
    plan=plan[:max(0,min(4,max_steps))]
    sources=[];snippets=[]
    for i,row in enumerate(plan[:4]):
        if not isinstance(row,dict) or row.get('tool') not in TOOLS:continue
        tool=row['tool'];query=str(row.get('query',''))[:1200]
        try:
            USAGE.note(f'Step {i+1}/4 · {tool}…')
            result,refs,partial=execute(tool,query,settings,use_cache,path)
            sources.extend(refs);errors.extend(partial)
            snippets.append({'tool':tool,'result':clip(compact(result),520)})
        except Exception as exc:
            errors.append(tool+': '+str(exc))
            # Failures are context for synthesis, not reasons to hide valid candidates.
            snippets.append({'tool':tool,'error':clip(str(exc),160)})
    dedup={s['id']:s for s in sources}
    return dict(snippets=snippets[:4],sources=list(dedup.values())[:5],errors=errors,steps=len(plan[:4]))
