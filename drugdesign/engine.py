"""Strict AI-only design orchestration with honest local chemistry verification.

No sequence generation, ranking, affinity or PK estimation occurs locally.
"""
from __future__ import annotations
from dataclasses import dataclass, field, asdict
from typing import Any
import re
import json
from rdkit import Chem
from Bio.SeqUtils.ProtParam import ProteinAnalysis
from . import ai_client
from .descriptors import rdkit_smiles_descriptors

WEIGHTS = {}  # no fabricated affinity or composite scores

@dataclass
class DesignRequest:
    cancer: str
    subtype: str
    application: str = "Theranostic"          # Diagnostic | Therapeutic | Theranostic
    construct: str = "Peptide + Linker + Chelator"
    mechanism: str = "Antagonist"             # Agonist | Antagonist
    stability: str = "High Metabolic Stability"
    half_life: str = "Long Half-Life"
    length: int | None = None
    n_candidates: int = 10
    target: str = "Auto-Select Optimal Target (AI)"
    instructions: str = ""
    seed: int = 0xD12A5


@dataclass
class Candidate:
    rank: int = 0
    kind: str = "peptide"                     # peptide | small_molecule
    receptor: str = ""
    motif_name: str = ""
    sequence: str = ""                        # display sequence with modifications
    codes: list[str] = field(default_factory=list)
    modifications: list[str] = field(default_factory=list)
    mechanism: str = ""
    linker: str = ""
    chelator: str = ""
    isotope: str = ""
    isotope_pair: str = ""
    smiles: str = ""                          # peptide / pharmacophore SMILES
    conjugate_smiles: str = ""                # full conjugate SMILES
    scores: dict[str, float] = field(default_factory=dict)
    rationale: dict[str, str] = field(default_factory=dict)
    descriptors: dict[str, Any] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)


DESIGN_SYSTEM = """You are a cautious peptide/radiopharmaceutical research assistant.
Propose literature-grounded research hypotheses, NOT validated drugs or clinical recommendations.
Never invent citations, binding data, half-lives, or confidence scores. State uncertainties.
Respect the explicit receptor, mechanism, candidate count, length, and all form constraints.
If infeasible, return fewer candidates and explain in errors. Do not pad sequences randomly.
Return ONLY a JSON object with keys candidates (array), errors (array of strings).
Every candidate must have these string fields:
target_receptor, sequence (full construct notation with D residues, cyclization and modifications),
canonical_sequence (one-letter uppercase standard L sequence ONLY when entire peptide is linear,
unmodified, free-terminal and standard; otherwise empty), linker, chelator, recommended_radioisotope,
mechanism, reference_scaffold, scientific_rationale (detailed target, substitutions, linker,
chelation/isotope rationale), estimated_smiles (complete covalently bonded construct, if known;
never disconnected peptide + linker fragments), references (array of citation strings),
uncertainties (string). Distinguish literature evidence from proposed modifications.
Do not claim an estimated SMILES is verified or a 3D conformer represents receptor binding.
"""

def validate_candidate(row, rank, req):
    required = ('target_receptor','sequence','canonical_sequence','linker','chelator',
                'recommended_radioisotope','mechanism','reference_scaffold','scientific_rationale',
                'estimated_smiles','uncertainties')
    if not isinstance(row,dict) or any(not isinstance(row.get(k),str) for k in required):
        raise ValueError('Candidate missing required scientific fields or has wrong field types.')
    if any(not row[k].strip() for k in ('target_receptor','sequence','mechanism','reference_scaffold','scientific_rationale')):
        raise ValueError('Target, sequence, mechanism, scaffold and rationale cannot be empty.')
    refs = row.get('references')
    if not isinstance(refs,list) or not refs or not all(isinstance(x,str) and x.strip() for x in refs):
        raise ValueError('Literature references are required (still require human verification).')
    if req.target != 'Auto-Select Optimal Target (AI)' and row['target_receptor'].casefold() != req.target.casefold():
        raise ValueError('AI changed the explicitly requested target.')
    if row['mechanism'].casefold() != req.mechanism.casefold():
        raise ValueError('AI changed the requested mechanism.')
    if req.construct == 'Peptide + Linker + Chelator' and any(not row[k].strip() for k in ('linker','chelator','recommended_radioisotope')):
        raise ValueError('Conjugate requires explicit linker, chelator and isotope.')
    c = Candidate(rank=rank, receptor=row['target_receptor'], sequence=row['sequence'],
                  motif_name=row['reference_scaffold'], mechanism=row['mechanism'],
                  linker=row['linker'], chelator=row['chelator'], isotope=row['recommended_radioisotope'])
    c.rationale = {'Scientific rationale (AI hypothesis)': row['scientific_rationale'],
                   'Reference scaffold': row['reference_scaffold'], 'References (not independently verified)': '\n'.join(refs),
                   'Uncertainties': row['uncertainties'] or 'Not supplied by model; experimental validation required.'}
    seq = row['canonical_sequence'].strip()
    standard = bool(seq and re.fullmatch('[ARNDCEQGHILKMFPSTWYV]{2,200}',seq)
                    and row['sequence'].strip()==seq and not c.linker and not c.chelator)
    smiles = row['estimated_smiles'].strip()
    if smiles and len(smiles)>30000:
        raise ValueError('SMILES exceeds safety size limit.')
    mol = Chem.MolFromSmiles(smiles) if smiles else None
    if smiles and mol is None:
        raise ValueError('RDKit rejected the AI SMILES.')
    if mol is not None and (len(Chem.GetMolFrags(mol)) != 1 or mol.GetNumHeavyAtoms()>1200):
        raise ValueError('Expected one connected construct with at most 1200 heavy atoms.')
    if standard:
        if req.length and len(seq)!=req.length:
            raise ValueError('Sequence does not match requested length.')
        built = Chem.MolFromSequence(seq)
        if mol is not None and Chem.MolToSmiles(mol) != Chem.MolToSmiles(built):
            raise ValueError('Estimated SMILES does not match the declared standard peptide.')
        mol = built
        pa = ProteinAnalysis(seq)
        c.descriptors.update(pi=round(pa.isoelectric_point(),3), net_charge_74=round(pa.charge_at_pH(7.4),3),
                             gravy=round(pa.gravy(),3), instability_index=round(pa.instability_index(),3))
        c.notes.append('ProtParam: linear standard peptide, free termini; empirical sequence descriptors, not efficacy predictions.')
    else:
        c.descriptors.update(pi=None, net_charge_74=None, gravy=None, instability_index=None)
        c.notes.append('pI, charge at pH 7.4, GRAVY and instability: unavailable for modified/cyclic/conjugated peptides; no misleading standard-sequence projection used.')
        if req.length:
            c.notes.append('Modified construct length requires manual verification against the requested length.')
    if mol is not None:
        c.smiles = Chem.MolToSmiles(mol, isomericSmiles=True)
        c.conjugate_smiles = c.smiles
        c.descriptors.update(rdkit_smiles_descriptors(c.smiles))
        c.notes.append('RDKit validates valence/connectivity only. AI structure-to-sequence identity, stereochemistry and pharmacology require expert review.' if not standard else 'SMILES built locally from the exact standard sequence.')
    else:
        c.notes.append('No reliable complete SMILES supplied: MW and structure unavailable; construct not locally validated.')
    c.rationale['Local verification limits'] = '\n'.join(c.notes)
    return c

class DesignEngine:
    def __init__(self, db):
        self.db = db

    def design(self, req, settings=None, history=None):
        s = ai_client.load_settings() if settings is None else settings
        if not ai_client.configured(s):
            raise ValueError('AI required. Open Settings → AI Providers, configure and enable an endpoint and model.')
        if not 1 <= req.n_candidates <= 30:
            raise ValueError('Candidate count must be between 1 and 30.')
        context = {'parameters':asdict(req), 'curated_targets':self.db.targets_for(req.cancer,req.subtype),
                   'linkers':self.db.list_rows('linkers'), 'chelators':self.db.list_rows('chelators')}
        messages = [{'role':'system','content':DESIGN_SYSTEM}]
        messages += list(history or [])[-12:]
        messages.append({'role':'user','content':json.dumps(context,ensure_ascii=False)})
        text = ai_client.chat(messages,s)
        data = ai_client.parse_json(text)
        rows = data.get('candidates')
        if not isinstance(rows,list) or len(rows)>req.n_candidates:
            raise ValueError('AI returned an invalid candidate array/count.')
        errors = data.get('errors',[])
        if not isinstance(errors,list) or not all(isinstance(e,str) for e in errors):
            raise ValueError('AI errors field must be an array of strings.')
        errors = list(errors)
        candidates = []
        for i,row in enumerate(rows):
            try:
                candidates.append(validate_candidate(row,i+1,req))
            except (ValueError,TypeError,KeyError) as exc:
                errors.append(f'Proposal {i+1} rejected: {exc}')
        if len(candidates)<req.n_candidates:
            errors.append(f'{len(candidates)}/{req.n_candidates} accepted for review; no local filler candidates generated.')
        return dict(request=req,candidates=candidates,errors=errors,weights={},targets=[],raw_ai=text)
