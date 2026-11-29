"""Local peptide construction is authoritative; model SMILES never substitute for a peptide."""
from functools import lru_cache
import re
from rdkit import Chem
from Bio.SeqUtils.ProtParam import ProteinAnalysis
from .chem import parse_sequence,build_peptide,resolve_residue_tags
from .descriptors import rdkit_smiles_descriptors,project_sequence

@lru_cache(maxsize=1)
def residue_catalog():
    from .seed_data import AMINO_ACIDS
    from .db import _expected_cips
    rows={}
    for source in AMINO_ACIDS:
        row=dict(source)
        ca,cb=resolve_residue_tags(row['kind'],row.get('sidechain'),_expected_cips(row))
        row.update(ca_tag=ca,cb_tag=cb,backbone_kind=row['kind'])
        if cb and row.get('sidechain'):row['sidechain']=row['sidechain'].replace('{ctag}',cb)
        rows[row['code3']]=row
    return rows

def peptide_molecule(notation,aa_map=None):
    notation=notation.strip().replace('–','-').replace('−','-')
    if not notation or len(notation)>2000:raise ValueError('Missing or oversized peptide notation.')
    if re.fullmatch('[ARNDCEQGHILKMFPSTWYV]{2,200}',notation):
        mol=Chem.MolFromSequence(notation)
        return mol,notation,False,[]
    rows=aa_map or residue_catalog()
    parsed=parse_sequence(notation,set(rows))
    if not 2<=len(parsed.residues)<=200:raise ValueError('Peptide must contain 2–200 supported residues.')
    # Never silently fold exocyclic tails into a head-to-tail ring.
    if any('folded into' in n or 'dropped' in n or 'consumed' in n for n in parsed.notes):
        raise ValueError('Ambiguous ring/cap topology; supply an explicit supported peptide notation.')
    if parsed.ring_mode=='disulfide' and sum(r.code3 in ('Cys','DCys') for r in parsed.residues)!=2:
        raise ValueError('Multiple cysteines require explicit bridge topology; no guessed disulfide.')
    mol=build_peptide(parsed.residues,rows,parsed.nterm_acetyl,parsed.cterm_amide,parsed.ring_mode,parsed.ring_span)
    projection=project_sequence([sp.code3 for sp in parsed.residues])
    modified=bool(parsed.ring_mode or parsed.nterm_acetyl or parsed.cterm_amide or
                  any(sp.d or sp.n_methyl or rows[sp.code3].get('category')!='standard' for sp in parsed.residues))
    return mol,projection,modified,parsed.notes

def verify_peptide(notation,aa_map=None):
    mol,sequence,modified,notes=peptide_molecule(notation,aa_map)
    if mol is None:raise ValueError('RDKit could not construct the peptide.')
    Chem.SanitizeMol(mol)
    smiles=Chem.MolToSmiles(mol,isomericSmiles=True)
    descriptors=rdkit_smiles_descriptors(smiles)
    descriptors.update(pi=None,net_charge_74=None,gravy=None,instability_index=None)
    if not modified and sequence:
        pa=ProteinAnalysis(sequence)
        descriptors.update(pi=round(pa.isoelectric_point(),3),net_charge_74=round(pa.charge_at_pH(7.4),3),
                           gravy=round(pa.gravy(),3),instability_index=round(pa.instability_index(),3))
        basis='Biopython: exact standard linear peptide, free termini.'
    else:
        basis='Modified/cyclic peptide: unsupported ProtParam values remain unavailable, not represented as exact measurements.'
    count=len(sequence) if re.fullmatch('[ARNDCEQGHILKMFPSTWYV]{2,200}',notation) else len(parse_sequence(notation,set(aa_map or residue_catalog())).residues)
    descriptors.update(residue_count=count,structure_scope='Locally assembled peptide component',descriptor_basis=basis)
    return dict(smiles=smiles,descriptors=descriptors,notes=notes+[basis],heavy_atoms=mol.GetNumHeavyAtoms())
