"""Chemistry core: sequence parsing, peptide assembly, conjugation."""

from __future__ import annotations

from rdkit import Chem

from drugdesign.chem import (build_peptide, couple_amide, parse_sequence,
                             validate_smiles)


def _aa(db):
    return db.amino_acid_map()


def test_parse_one_letter(db):
    parsed = parse_sequence("GRGDSP", set(_aa(db)))
    assert len(parsed.residues) == 6
    assert parsed.residues[0].code3 == "Gly"
    assert parsed.ring_mode is None


def test_parse_modified_tokens(db):
    known = set(_aa(db))
    parsed = parse_sequence("D-Phe-Gln-D-Trp-Ala-Val-Gly-Cys", known)
    assert parsed.residues[0].d is True
    assert parsed.residues[0].code3 == "Phe"
    parsed2 = parse_sequence("NMe-Gly", known)
    assert parsed2.residues[0].n_methyl is True


def test_parse_cyclic(db):
    parsed = parse_sequence("c(RGDfK)", set(_aa(db)))
    assert parsed.ring_mode is not None
    assert len(parsed.residues) == 5


def test_build_linear_peptide(db):
    rows = _aa(db)
    parsed = parse_sequence("YHWYGYTPQNVI", set(rows))
    mol = build_peptide(list(parsed.residues), rows)
    smi = Chem.MolToSmiles(mol)
    ok, msg = validate_smiles(smi)
    assert ok, msg
    assert mol.GetNumAtoms() > 40


def test_build_cyclic_peptide(db):
    rows = _aa(db)
    parsed = parse_sequence("cyclo(Tyr-D-Orn-Arg-2-Nal-Gly)", set(rows))
    mol = build_peptide(list(parsed.residues), rows,
                        ring_mode=parsed.ring_mode,
                        ring_span=(0, len(parsed.residues) - 1))
    assert mol.GetNumAtoms() > 40
    # macrocycle: no free carboxylic acid terminus
    acid = Chem.MolFromSmarts("[CX3](=[OX1])[OX2H1]")
    # (cyclic peptide may still carry side-chain acids - Arg/Orn none here;
    # Tyr/Gly/2-Nal/Nal no COOH side chains -> expect no match)
    assert mol.GetSubstructMatches(acid) == ()


def test_amide_coupling_joins_molecules(db):
    rows = _aa(db)
    parsed = parse_sequence("YHWYGYTPQNVI", set(rows))
    pep = build_peptide(list(parsed.residues), rows)
    acid = Chem.MolFromSmiles("CCCCCCCCCC(=O)O")  # decanoic acid
    prod = couple_amide(acid, pep) or couple_amide(pep, acid)
    assert prod is not None
    # joined molecule must contain BOTH fragments (heavy atoms ~ sum - 1)
    expected = acid.GetNumHeavyAtoms() + pep.GetNumHeavyAtoms() - 1
    assert abs(prod.GetNumHeavyAtoms() - expected) <= 1


def test_d_stereo_flip(db):
    rows = _aa(db)
    l_phe = rows["Phe"]["smiles"]
    parsed = parse_sequence("D-Phe", set(rows))
    mol = build_peptide(list(parsed.residues), rows)
    d_smi = Chem.MolToSmiles(mol)
    assert d_smi != l_phe  # D residue differs from L reference


def test_validate_smiles_rejects_junk():
    ok, msg = validate_smiles("this-is-not-smiles")
    assert not ok and msg
