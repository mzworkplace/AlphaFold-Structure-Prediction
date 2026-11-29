"""AI contract, fail-closed behavior, real chemistry and honest missing values."""
import json
from dataclasses import replace
import pytest
from drugdesign import ai_client
from drugdesign.engine import DesignEngine,DesignRequest,validate_candidate

def request(**kwargs):
    return DesignRequest('Breast Cancer','Triple-Negative (TNBC)',construct='Bare Peptide Only',target='CXCR4',n_candidates=1,search_enabled=False,**kwargs)

def test_requires_provider(db):
    with pytest.raises(ValueError,match='AI required'):
        DesignEngine(db).design(request(),dict(ai_client.DEFAULT_SETTINGS))

def test_standard_descriptors(design_result):
    c=design_result['candidates'][0]
    assert c.receptor=='CXCR4' and c.sequence=='RGD'
    assert 340<c.descriptors['mw']<350
    assert 0<c.descriptors['pi']<14
    assert isinstance(c.descriptors['instability_index'],float)
    assert not c.scores

def test_no_filler(db,proposal,monkeypatch):
    monkeypatch.setattr(ai_client,'chat',lambda *a,**kw:json.dumps({'candidates':[proposal],'errors':[]}))
    req=replace(request(),n_candidates=5)
    result=DesignEngine(db).design(req,{**ai_client.DEFAULT_SETTINGS,'enabled':True,'api_key':'test'})
    assert len(result['candidates'])==1 and '1/5' in result['errors'][-1]

def test_no_fallback_on_network_error(db,monkeypatch):
    def fail(*a,**kw):raise ValueError('provider offline')
    monkeypatch.setattr(ai_client,'chat',fail)
    with pytest.raises(ValueError,match='offline'):
        DesignEngine(db).design(request(),{**ai_client.DEFAULT_SETTINGS,'enabled':True,'api_key':'test'})

@pytest.mark.parametrize('field,value', [('target_receptor','EGFR'),('mechanism','Agonist')])
def test_reject_bad_proposals(proposal,field,value):
    proposal[field]=value
    with pytest.raises(ValueError):validate_candidate(proposal,1,request())

def test_mismatch_structure(proposal):
    proposal['estimated_smiles']='CCO'
    c=validate_candidate(proposal,1,request())
    assert c.descriptors['mw']>340 and c.smiles!='CCO'
    assert any('ignored' in n for n in c.notes)

def test_modified_no_projection(proposal):
    proposal.update(sequence='cyclo(D-Arg-Gly-Asp)',peptide_sequence='cyclo(D-Arg-Gly-Asp)',canonical_sequence='',estimated_smiles='')
    c=validate_candidate(proposal,1,request())
    assert c.descriptors['pi'] is None and 320<c.descriptors['mw']<340
    assert c.smiles

def test_disconnected_rejected(proposal):
    proposal.update(sequence='DOTA-RGD',canonical_sequence='',estimated_smiles='CCO.NCC(=O)O')
    with pytest.raises(ValueError,match='conflicts'):validate_candidate(proposal,1,request())

def test_missing_fields(proposal):
    del proposal['scientific_rationale']
    with pytest.raises(ValueError):validate_candidate(proposal,1,request())

def test_conjugate_missing_parts(proposal):
    req=replace(request(),construct='Peptide + Linker + Chelator')
    with pytest.raises(ValueError,match='Conjugate'):validate_candidate(proposal,1,req)
