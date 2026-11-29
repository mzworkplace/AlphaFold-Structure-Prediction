"""Controlled provider/network fixtures, NOT authenticated model/biological validation."""
import json
from dataclasses import asdict
import pytest
from rdkit import Chem
from drugdesign import ai_client,literature,research,compounds,agent
from drugdesign.engine import DesignEngine,DesignRequest,validate_candidate
from drugdesign.peptide_builder import verify_peptide,peptide_molecule
from drugdesign.token_engine import TASK_CAPS

SETTINGS={**ai_client.DEFAULT_SETTINGS,'enabled':True,'api_key':'TEST ONLY'}

def five(proposal,target):
    return [{**proposal,'target_receptor':target,'sequence':seq,'peptide_sequence':seq,'canonical_sequence':seq,
             'parent_sequence':'','references':[],'literature_inspiration':'De novo hypothesis',
             'estimated_smiles':'O=C(O)CCCc1ccc(I)cc1','linker':'TXA','chelator':'DOTA','recommended_radioisotope':'177Lu'}
            for seq in ('ARGDG','ARGDS','ARGDA','ARGDV','ARGDT')]

def test_trop2_five_button_pipeline_without_citations(db,proposal,monkeypatch):
    rows=five(proposal,'Trop-2')
    monkeypatch.setattr(literature,'search',lambda *a,**k:literature.SearchResult('TEST',[],['offline']))
    monkeypatch.setattr(ai_client,'chat',lambda *a,**k:json.dumps({'candidates':rows}))
    result=DesignEngine(db).design(DesignRequest('Breast Cancer','Triple-Negative (TNBC)',target='Trop-2',n_candidates=5),SETTINGS)
    assert len(result['candidates'])==5 and not any('rejected' in e for e in result['errors'])
    for candidate in result['candidates']:
        assert candidate.rationale['Literature status']=='De Novo / Needs Literature Verification'
        assert candidate.descriptors['mw']>450 and candidate.descriptors['residue_count']==5
        assert candidate.descriptors['net_charge_74'] is not None
        assert not candidate.conjugate_smiles and 'peptide component' in ' '.join(candidate.notes)
        assert Chem.MolFromSmiles(candidate.smiles).GetNumHeavyAtoms()>30

@pytest.mark.parametrize('refs',[[],None,['PMID:INVENTED'],['Author 2026 (unverified)']])
def test_unmatched_citations_warn_not_reject(db,proposal,refs):
    result=DesignEngine(db).validate_response(json.dumps({'candidates':[{**proposal,'references':refs}]}),
        DesignRequest('Breast Cancer','TNBC',target='CXCR4',construct='Bare Peptide Only',n_candidates=1),
        evidence=literature.SearchResult('TEST',[],[]))
    assert len(result['candidates'])==1 and 'De Novo' in result['candidates'][0].rationale['Literature status']

@pytest.mark.parametrize('wrap',[lambda t:t,lambda t:'```json\n'+t+'\n```',lambda t:'Here are the proposals:\n```json\n'+t+'\n```\nReview carefully.'])
def test_egfr_persian_chat_hidden_json_and_shared_validation(db,proposal,monkeypatch,wrap):
    rows=five(proposal,'EGFR')
    monkeypatch.setattr(agent,'research',lambda *a,**k:dict(snippets=[],sources=[],errors=['Offline literature'],steps=0))
    def respond(*a,**kw):
        assert kw['task']=='design_chat'
        return wrap(json.dumps({'candidates':rows}))
    monkeypatch.setattr(ai_client,'chat',respond)
    req=DesignRequest('Glioblastoma','Classical',target='EGFR',n_candidates=5)
    answer=research.design_chat('پپتیدم را با دقت طراحی کن',json.dumps({'request':asdict(req)}),[],'',SETTINGS)
    assert answer.payload and '"candidates"' not in answer.text
    result=DesignEngine(db).validate_response(json.dumps(answer.payload['proposal']),req,evidence=literature.SearchResult(**answer.payload['evidence']))
    assert len(result['candidates'])==5
    assert all(c.descriptors['pi'] is not None and c.descriptors['instability_index'] is not None for c in result['candidates'])
    assert TASK_CAPS['design_chat']==TASK_CAPS['design']

@pytest.mark.parametrize('name',['TXA','IPBA','DOTA','NOTA','Macropa'])
def test_abbreviations_offline_resolve_rdkit(name):
    r=compounds.resolve(name,online=False)
    assert r['offline'] and r['source']['id'].startswith('BUILTIN:')
    assert r['properties']['mw']>100 and r['properties']['formula'] and Chem.MolFromSmiles(r['smiles'])

def test_txa_pubchem_resolve_preview_and_approved_insert(db,monkeypatch):
    calls=[]
    def pubchem(url,**kw):
        calls.append(url)
        if '/synonyms/' in url:return {'InformationList':{'Information':[{'Synonym':['TXA','Tranexamic acid']}]}}
        return {'PropertyTable':{'Properties':[{'CID':5526,'SMILES':'NCC1CCC(CC1)C(=O)O','IUPACName':'TEST identity fixture','MolecularWeight':'9999'}]}}
    monkeypatch.setattr(compounds,'request_json',pubchem)
    answer=research.database_chat('Search and add linker TXA (Tranexamic acid)','amino_acids',[],'',SETTINGS)
    assert len(calls)==2 and 'Tranexamic%20acid' in calls[0]
    assert answer.payload['table']=='linkers'
    row=answer.payload['entries'][0]
    assert 157<row['mw']<158 and row['mw']!=9999 and 'C8H15NO2' in row['notes']
    assert 'CID:5526' in row['notes'] and '| MW |' in answer.text
    before=db.conn.execute('SELECT count(*) FROM linkers WHERE name=?',(row['name'],)).fetchone()[0]
    assert before==0  # no insertion before approval
    preview=json.loads(json.dumps(answer.payload['entries']))
    compounds.approve_rows(db,'linkers',answer.payload['entries'],preview)
    inserted=db.conn.execute('SELECT * FROM linkers WHERE name=?',(row['name'],)).fetchone()
    assert inserted and abs(inserted['mw']-157.21)<.1
    edited=[{**row,'smiles':'CCO'}]
    with pytest.raises(ValueError,match='edited'):compounds.approve_rows(db,'linkers',edited,preview)


def test_pubchem_offline_automatic_fallback(monkeypatch):
    def fail(*a,**k):raise ValueError('offline fixture')
    monkeypatch.setattr(compounds,'request_json',fail)
    answer=research.database_chat('Search and add linker TXA (Tranexamic acid)','linkers',[],'',SETTINGS)
    assert answer.payload and 'Offline' in answer.text and 'OFFLINE BUILT-IN' in answer.payload['entries'][0]['notes']
    assert answer.errors and 'supply' not in answer.text.lower()


def test_agent_four_tools_and_failure_continuation(monkeypatch):
    plan=[{'tool':t,'query':'TEST'} for t in ('literature','uniprot','rcsb','local_db','pubchem')]
    monkeypatch.setattr(ai_client,'chat',lambda *a,**k:json.dumps({'tools':plan}))
    calls=[]
    def execute(tool,*a,**k):
        calls.append(tool)
        if tool=='uniprot':raise ValueError('unavailable fixture')
        return 'test '*1000,[],[]
    monkeypatch.setattr(agent,'execute',execute)
    result=agent.research('TEST EGFR',SETTINGS)
    assert calls==['literature','uniprot','rcsb','local_db'] and result['steps']==4
    assert result['errors'] and len(json.dumps(result['snippets']).encode())<2800


def test_uniprot_rcsb_parsers(monkeypatch):
    def fixture(url,**kw):
        if 'uniprot' in url:return {'results':[{'primaryAccession':'P00533','uniProtkbId':'EGFR_HUMAN','sequence':{'value':'TEST'},'features':[{'type':'Domain','description':'TEST domain'}]}]}
        if 'rcsbsearch' in url:return {'result_set':[{'identifier':'1M17'}]}
        return {'struct':{'title':'TEST PDB metadata fixture'},'rcsb_entry_info':{'resolution_combined':[2.6]}}
    monkeypatch.setattr(agent,'request_json',fixture)
    assert 'Domain' in agent.uniprot('EGFR')[0]['abstract']
    assert 'TEST' in agent.uniprot('EGFR')[0]['abstract'] and 'NOT full' in agent.uniprot('EGFR')[0]['abstract']
    assert agent.rcsb('EGFR')[0]['id']=='PDB:1M17'


def test_all_standard_residue_assembly_matches_rdkit():
    from drugdesign.chem import _ONE_LETTER
    for one,three in _ONE_LETTER.items():
        actual,*_=peptide_molecule(three+'-Gly')
        expected=Chem.MolFromSequence(one+'G')
        assert Chem.MolToSmiles(actual)==Chem.MolToSmiles(expected),three


def test_d_and_cycle_real_structure_no_fake_projection():
    d=verify_peptide('D-Arg-Gly-Asp')
    standard=verify_peptide('RGD')
    assert d['descriptors']['mw']==standard['descriptors']['mw']
    assert d['smiles']!=standard['smiles'] and d['descriptors']['pi'] is None
    cyclic=verify_peptide('cyclo(D-Arg-Gly-Asp)')
    assert 328<cyclic['descriptors']['mw']<329 and cyclic['descriptors']['pi'] is None


def test_unsupported_notation_rejected(proposal):
    row={**proposal,'sequence':'unknown-Gly-Asp','peptide_sequence':'unknown-Gly-Asp','canonical_sequence':''}
    with pytest.raises((ValueError,KeyError)):validate_candidate(row,1,DesignRequest('Breast Cancer','TNBC',target='CXCR4',construct='Bare Peptide Only'))


def test_agent_unicode_context_budget_and_source_ids():
    result=dict(snippets=[{'tool':'uniprot','result':'پروتئین '*300} for _ in range(4)],sources=[{'id':'UniProt:'+str(i),'title':'پروتئین '*80} for i in range(5)])
    context=agent.context(result)
    from drugdesign.token_engine import compact
    assert len(compact(context).encode('utf-8'))<=2800
    assert context['source_index'][0]['id']=='UniProt:0'
