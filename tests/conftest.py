"""Explicit TEST FIXTURES: provider responses here are never used by the application."""
import sys
from pathlib import Path
import pytest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))

@pytest.fixture(scope='session')
def db(tmp_path_factory):
    from drugdesign.db import Database
    d=Database(tmp_path_factory.mktemp('db')/'test.db');yield d;d.close()

@pytest.fixture
def proposal():
    return dict(target_receptor='CXCR4',sequence='RGD',canonical_sequence='RGD',linker='',chelator='',recommended_radioisotope='',
        mechanism='Antagonist',reference_scaffold='TEST fixture only; not a CXCR4 ligand',scientific_rationale='Transport/descriptor test fixture; no pharmacological claim.',
        peptide_sequence='RGD',parent_sequence='RAD',differences='TEST fixture substitution only',literature_inspiration='TEST only, not a design',estimated_smiles='',references=['TEST fixture citation (not scientific evidence)'],uncertainties='Not a real design.')

@pytest.fixture
def design_result(db,proposal,monkeypatch):
    import json
    from drugdesign import ai_client
    from drugdesign.engine import DesignEngine,DesignRequest
    monkeypatch.setattr(ai_client,'chat',lambda *args,**kwargs:json.dumps({'candidates':[proposal],'errors':[]}))
    req=DesignRequest('Breast Cancer','Triple-Negative (TNBC)',construct='Bare Peptide Only',target='CXCR4',n_candidates=1,search_enabled=False)
    s={**ai_client.DEFAULT_SETTINGS,'enabled':True,'api_key':'test-only'}
    return DesignEngine(db).design(req,s)
