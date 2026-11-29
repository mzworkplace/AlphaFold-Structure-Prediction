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
        sequence=r.get('sequence',{}).get('value','')
        domains=[]
        for feature in features:
            if feature.get('type') not in ('Domain','Region','Binding site'):continue
            location=feature.get('location',{})
            domains.append(feature.get('type','')+' '+clip(feature.get('description',''),55)+' '+str(location.get('start',{}).get('value','?'))+'-'+str(location.get('end',{}).get('value','?')))
            if len(domains)==3:break
        excerpt='Sequence prefix (NOT full; length '+str(len(sequence))+'): '+sequence[:80]+'; Domains/regions: '+'; '.join(domains)
        rows.append(dict(id='UniProt:'+accession,title=r.get('uniProtkbId',accession),url='https://www.uniprot.org/uniprotkb/'+accession,
            abstract=clip(excerpt,390),backend='UniProt'))
    return rows

def rcsb(query):
    payload={'query':{'type':'terminal','service':'full_text','parameters':{'value':query}},'return_type':'entry','request_options':{'paginate':{'start':0,'rows':3}}}
    body=request_json('https://search.rcsb.org/rcsbsearch/v2/query',payload=payload,scope='protein',timeout=12,retries=0)
    rows=[]
    for r in body.get('result_set',[])[:3]:
        pid=r['identifier'];detail=request_json('https://data.rcsb.org/rest/v1/core/entry/'+quote(pid,safe=''),scope='protein',timeout=8,retries=0)
        rows.append(dict(id='PDB:'+pid,title=detail.get('struct',{}).get('title',pid),url='https://www.rcsb.org/structure/'+pid,abstract=clip(compact({'resolution_A':detail.get('rcsb_entry_info',{}).get('resolution_combined'),'experimental_methods':[e.get('method','') for e in detail.get('exptl',[])],'polymer_entities':detail.get('rcsb_entry_info',{}).get('polymer_entity_count'),'scope':'Search hit; target-chain identity must be checked before modeling.'}),290),backend='RCSB PDB'))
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
            snippets.append({'tool':tool,'result':clip_bytes(compact(result),420)})
        except Exception as exc:
            errors.append(tool+': '+str(exc))
            # Failures are context for synthesis, not reasons to hide valid candidates.
            snippets.append({'tool':tool,'error':clip(str(exc),160)})
    dedup={s['id']:s for s in sources}
    return dict(snippets=snippets[:4],sources=list(dedup.values())[:5],errors=errors,steps=len(plan[:4]))


def clip_bytes(text,limit):
    data=str(text).encode('utf-8')
    return str(text) if len(data)<=limit else data[:limit-16].decode('utf-8','ignore')+' [truncated]'

def context(result):
    """Scientific context incl. usable citation IDs, <=2800 UTF-8 bytes (~700 English tokens)."""
    snippets=[{k:clip_bytes(v,420) for k,v in row.items()} for row in result['snippets'][:4]]
    sources=[{'id':clip_bytes(s['id'],60),'title':clip_bytes(s['title'],65)} for s in result['sources'][:5]]
    value={'snippets':snippets,'source_index':sources}
    while len(compact(value).encode('utf-8'))>2800 and value['snippets']:
        value['snippets'].pop()
    return value
