"""Name/abbreviation resolution with independently computed, never model-estimated properties."""
from urllib.parse import quote
import re
from rdkit import Chem
from .network import request_json
from .descriptors import rdkit_smiles_descriptors
from .token_engine import USAGE

ALIASES={'TXA':'Tranexamic acid','IPBA':'4-(p-iodophenyl)butyric acid','DOTA':'DOTA','NOTA':'NOTA','MACROPA':'Macropa'}

def requested_name(question):
    for alias,name in ALIASES.items():
        if re.search(r'(?i)(?<![a-z])'+alias+r'(?![a-z])',question) or name.casefold() in question.casefold():return name
    return re.sub(r'(?i)\b(search|and|add|linker|chelator|compound|please|find|database|to|the)\b',' ',question).strip(' .:')[:180]

def builtins():
    from .seed_data import LINKERS,CHELATORS
    rows={r['name'].split(' (')[0].upper():dict(r) for r in LINKERS+CHELATORS}
    # Trans relationship encoded explicitly; offline identity still requires verification.
    rows['TXA']=dict(name='Tranexamic acid',smiles='NCC1CCC(CC1)C(=O)O',notes='Tranexamic acid connectivity; trans stereochemistry unresolved in offline record.')
    return rows

def resolve(name,*,online=True):
    original=name.strip();key=original.upper()
    name=ALIASES.get(key,original)
    for alias,full in ALIASES.items():
        if name.casefold()==full.casefold():key=alias;break
    errors=[]
    if online:
        USAGE.note('Querying PubChem → names, IUPAC, SMILES and properties…')
        try:
            url='https://pubchem.ncbi.nlm.nih.gov/rest/pug/compound/name/'+quote(name,safe='')
            body=request_json(url+'/property/IsomericSMILES,IUPACName,MolecularFormula,MolecularWeight,XLogP/JSON',scope='chemical',timeout=12,retries=0)
            row=body['PropertyTable']['Properties'][0]
            smiles=row.get('SMILES') or row.get('IsomericSMILES') or row.get('ConnectivitySMILES')
            if not smiles:raise ValueError('PubChem response has no usable SMILES.')
            synonyms=[]
            try:synonyms=request_json('https://pubchem.ncbi.nlm.nih.gov/rest/pug/compound/cid/'+str(row['CID'])+'/synonyms/JSON',scope='chemical',timeout=8,retries=0)['InformationList']['Information'][0]['Synonym'][:5]
            except Exception as exc:errors.append('Synonyms unavailable: '+str(exc))
            source=dict(id='CID:'+str(row['CID']),title=name,url='https://pubchem.ncbi.nlm.nih.gov/compound/'+str(row['CID']),abstract=row.get('IUPACName',''),backend='PubChem')
            return validated(name,smiles,source,False,errors,iupac=row.get('IUPACName',''),synonyms=synonyms)
        except Exception as exc:errors.append('PubChem unavailable: '+str(exc))
    row=builtins().get(key)
    if row:
        source=dict(id='BUILTIN:'+key,title=name+' — offline knowledge; needs verification',url='',abstract=row.get('notes',''),backend='Built-in / unverified')
        return validated(name,row['smiles'],source,True,errors)
    raise ValueError('No verified identity or built-in record found. Try the full compound name; no manual SMILES or numerical properties required. '+' | '.join(errors))

def validated(name,smiles,source,offline,errors,**extra):
    USAGE.note('Validating RDKit → calculating MW, LogP and formula…')
    mol=Chem.MolFromSmiles(smiles)
    if mol is None or len(Chem.GetMolFrags(mol))!=1:raise ValueError('RDKit rejected compound connectivity.')
    smiles=Chem.MolToSmiles(mol,isomericSmiles=True)
    return dict(name=name,smiles=smiles,properties=rdkit_smiles_descriptors(smiles),source=source,offline=offline,errors=errors,**extra)

def preview_row(record,table):
    from .db import TABLES
    allowed={c[0] for c in TABLES[table]['columns']}
    notes=('OFFLINE BUILT-IN / NEEDS VERIFICATION. ' if record['offline'] else 'PubChem resolved. ')
    if record['name'].casefold()=='tranexamic acid':notes+='Verify trans stereochemistry for synthesis; identity/descriptors reflect the supplied structure. '
    notes+=record['source']['id']+' '+record['source']['url']+'\n'+record['source'].get('abstract','')+'\nRDKit computed: '+str(record['properties'])
    if table=='linkers':
        row=dict(name=record['name'],smiles=record['smiles'],notes=notes,linker_class='Needs classification',pk_role='Needs verification')
    else:row=dict(name=record['name'],smiles=record['smiles'],notes=notes)
    row.update({k:v for k,v in record['properties'].items() if k in ('mw','logp')})
    return {k:v for k,v in row.items() if k in allowed}

def approve_rows(db,table,rows,preview):
    """Edited structures cannot inherit a resolution record; approval always recalculates properties."""
    import json
    if json.dumps(rows,sort_keys=True,ensure_ascii=False)!=json.dumps(preview,sort_keys=True,ensure_ascii=False):
        raise ValueError('Preview was edited. Run the assistant again to resolve and validate changed records before approval.')
    from .token_engine import USAGE
    USAGE.note('Validating RDKit → inserting approved batch…')
    for row in rows:
        smiles=row.get('smiles') or row.get('motif_smiles')
        if smiles:
            props=rdkit_smiles_descriptors(smiles)
            if Chem.MolFromSmiles(smiles) is None:raise ValueError('Invalid structure.')
            for key in ('mw','logp'):
                if key in row:row[key]=props[key]
    return db.insert_batch(table,rows)
