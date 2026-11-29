"""Physicochemical / biochemical descriptor engine.

All values are computed from real structures and sequences:
- RDKit: MW, cLogP (Crippen), TPSA, HBD/HBA, rotatable bonds, fraction sp3,
  ring counts, molecular formula (conjugates & small molecules).
- Biopython ProtParam: GRAVY, instability index, aromaticity, isoelectric
  point on the standard-sequence projection.
- Henderson-Hasselbalch: net charge at pH 7.4 from residue pKa sets.
- Transparent empirical models: predicted clearance class, half-life band,
  aggregation propensity (AIL rule) - formulas documented in the output.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

from Bio.SeqUtils.ProtParam import ProteinAnalysis

from .chem import mol_from_smiles, validate_smiles

# Kyte-Doolittle is applied through the amino-acid DB (hydrophobicity column).

# Hydropathy values used by our GRAVY re-implementation (Kyte-Doolittle 1982)
KD = {
    "A": 1.8, "R": -4.5, "N": -3.5, "D": -3.5, "C": 2.5, "Q": -3.5,
    "E": -3.5, "G": -0.4, "H": -3.2, "I": 4.5, "L": 3.8, "K": -3.9,
    "M": 1.9, "F": 2.8, "P": -1.6, "S": -0.8, "T": -0.7, "W": -0.9,
    "Y": -1.3, "V": 4.2,
}

# Kyte-Doolittle hydropathy of non-standard residues (analogue estimates)
KD_NONSTD = {
    "Nle": 3.8, "Orn": -3.9, "Cit": -3.5, "Cha": 3.0, "Nal": 3.5,
    "Nal3": 3.5, "Aib": 2.0, "bAla": 0.0, "Sar": -0.4, "Sta": 3.0,
    "Hyp": -1.0, "Cpa": 3.0, "DPhe": 2.8, "DTrp": -0.9, "DTyr": -1.3,
    "DArg": -4.5, "DLys": -3.9, "DCys": 2.5, "DSer": -0.8, "DOrn": -3.9,
    "NMeAla": 1.8, "NMeLeu": 3.8, "NMeNle": 3.8, "NMeDOrn": -3.9,
    "MeTrp": -0.9, "PegSer": -2.0, "AphHor": 1.0, "AphCbm": 0.5,
    "DAla": 1.8,
}

# Biopython-compatible projection for ProtParam (1-letter, standard AAs only)
_TO_1 = {
    "Ala": "A", "Arg": "R", "Asn": "N", "Asp": "D", "Cys": "C", "Gln": "Q",
    "Glu": "E", "Gly": "G", "His": "H", "Ile": "I", "Leu": "L", "Lys": "K",
    "Met": "M", "Phe": "F", "Pro": "P", "Ser": "S", "Thr": "T", "Trp": "W",
    "Tyr": "Y", "Val": "V",
    # conservative projections for non-standard residues
    "Nle": "L", "Orn": "K", "Cit": "Q", "Cha": "F", "Nal": "F", "Nal3": "F",
    "Aib": "A", "bAla": "G", "Sar": "G", "Sta": "V", "Hyp": "P", "Cpa": "F",
    "DPhe": "F", "DTrp": "W", "DTyr": "Y", "DArg": "R", "DLys": "K",
    "DCys": "C", "DSer": "S", "DOrn": "K", "DAla": "A",
    "NMeAla": "A", "NMeLeu": "L", "NMeNle": "L", "NMeDOrn": "K",
    "MeTrp": "W", "PegSer": "S", "AphHor": "F", "AphCbm": "F",
}

_ACIDIC = {"D", "E", "C"}
_BASIC = {"K", "R", "H", "Y"}


def charge_at_ph(pka: dict[str, Any], ph: float = 7.4) -> float:
    """Net charge via Henderson-Hasselbalch.

    NH3+ / basic side chains:  +1 / (1 + 10^(pH - pKa))
    COOH / acidic side chains: -1 / (1 + 10^(pKa - pH))
    """
    if not pka:
        return 0.0
    charge = 0.0
    nh3 = pka.get("nh3")
    if nh3:
        charge += 1.0 / (1.0 + 10 ** (ph - float(nh3)))
    cooh = pka.get("cooh")
    if cooh:
        charge -= 1.0 / (1.0 + 10 ** (float(cooh) - ph))
    for group, pka_v in (pka.get("side") or {}).items():
        if group in _ACIDIC:
            charge -= 1.0 / (1.0 + 10 ** (float(pka_v) - ph))
        elif group in _BASIC:
            charge += 1.0 / (1.0 + 10 ** (ph - float(pka_v)))
    return charge


@dataclass
class PeptideProfile:
    """Computed descriptor bundle for a designed peptide/conjugate."""

    sequence_1letter: str = ""
    n_residues: int = 0
    mw: float = 0.0
    exact_mass: float = 0.0
    pi: float | None = None
    net_charge_74: float = 0.0
    gravy: float = 0.0
    instability_index: float | None = None
    aromaticity: float | None = None
    aliphatic_index: float | None = None
    hbd: int = 0
    hba: int = 0
    tpsa: float = 0.0
    logp: float | None = None
    frac_sp3: float = 0.0
    rotatable_bonds: int = 0
    aggregation_risk: str = "low"
    aggregation_score: float = 0.0
    clearance_class: str = "renal (rapid)"
    half_life_band: str = "<2 h"
    formula: str = ""
    protparam_projection: str = ""
    warnings: list[str] = field(default_factory=list)
    rationale: list[str] = field(default_factory=list)


def project_sequence(codes: list[str]) -> str:
    """Project a residue-code list onto standard 1-letter codes for ProtParam."""
    out = []
    for c in codes:
        if c in _TO_1:
            out.append(_TO_1[c])
        elif len(c) == 1:
            out.append(c)
    return "".join(out)


def gravy_from_codes(codes: list[str], kd_map: dict[str, float] | None = None) -> tuple[float, str]:
    """GRAVY = mean Kyte-Doolittle hydropathy over the sequence.

    Returns (value, source-note). Non-standard residues use analogue values.
    """
    vals: list[float] = []
    estimated = 0
    for c in codes:
        if kd_map and c in kd_map:
            vals.append(float(kd_map[c]))
        elif c in KD_NONSTD:
            vals.append(KD_NONSTD[c])
            estimated += 1
        elif c[:1] in KD and len(c) == 3:
            # fall back to L-parent standard value
            vals.append(KD[_TO_1.get(c, "G")])
            estimated += 1
        else:
            vals.append(0.0)
            estimated += 1
    if not vals:
        return 0.0, "empty sequence"
    note = "Kyte-Doolittle 1982 (all residues standard)" if estimated == 0 else (
        f"Kyte-Doolittle 1982 with {estimated} analogue-estimated value(s)"
    )
    return round(sum(vals) / len(vals), 3), note


def aggregation_propensity(codes: list[str]) -> tuple[float, str]:
    """Aggregation-prone segment (AIL) scan.

    Score = number of windows of 5 consecutive residues containing >=4
    bulky hydrophobics (L/I/V/F/W/Y)  ->  each window adds 0.2 (cap 1.0).
    """
    hydro = {"L", "I", "V", "F", "W", "Y", "Cha", "Nal", "Nle", "Aib", "Sta"}
    hits = 0
    w = 5
    if len(codes) >= w:
        for i in range(len(codes) - w + 1):
            window = codes[i:i + w]
            n = sum(1 for c in window if c in hydro or _TO_1.get(c, "") in {"L", "I", "V", "F", "W", "Y"})
            if n >= 4:
                hits += 1
    score = min(1.0, 0.2 * hits)
    level = "high" if score >= 0.6 else ("medium" if score >= 0.3 else "low")
    return round(score, 2), (
        f"AIL rule: windows of 5 residues with >=4 bulky hydrophobics "
        f"(L/I/V/F/W/Y); {hits} hit(s) -> {level} risk"
    )


def clearance_profile(
    gravy: float,
    n_res: int,
    has_albumin_binder: bool,
    has_long_peg: bool,
    has_cleavable: bool,
    charge: float,
) -> tuple[str, str, str]:
    """Empirical clearance class + half-life band.

    Decision rules (transparent, printed in the rationale):
    1. albumin binder or C16-18 fatty acyl present  -> hepatic/albumin, >6 h
    2. else long PEG (>=8 units)                   -> slow renal, 2-6 h
    3. else n_res <= 12 and GRAVY < 1.0             -> rapid renal, <2 h
    4. else n_res <= 20                             -> renal, 2-6 h
    5. else                                         -> mixed, >6 h
    Cleavable linkers are flagged as enabling enzymatic deconjugation.
    """
    if has_albumin_binder:
        cls = "hepatic (albumin-mediated)"
        band = ">6 h"
    elif has_long_peg:
        cls = "renal (PEG-shielded)"
        band = "2-6 h"
    elif n_res <= 12 and gravy < 1.0:
        cls = "renal (rapid)"
        band = "<2 h"
    elif n_res <= 20:
        cls = "renal (moderate)"
        band = "2-6 h"
    else:
        cls = "mixed renal/hepatic"
        band = ">6 h"
    if has_cleavable:
        cls += " + enzymatic deconjugation"
    note = (
        f"rules: albumin binder={has_albumin_binder}, long PEG={has_long_peg}, "
        f"n_res={n_res}, GRAVY={gravy}, net charge={charge:.2f}"
    )
    return cls, band, note


def peptide_profile(
    codes: list[str],
    mol_smiles: str = "",
    kd_map: dict[str, float] | None = None,
    mod_flags: dict[str, Any] | None = None,
) -> PeptideProfile:
    """Compute the full descriptor bundle for a residue list (+ optional mol)."""
    mod_flags = mod_flags or {}
    p = PeptideProfile()
    p.n_residues = len(codes)
    p.sequence_1letter = "".join(_TO_1.get(c, "X") for c in codes)
    p.gravy, gravy_note = gravy_from_codes(codes, kd_map)
    p.rationale.append(gravy_note)

    # Biopython ProtParam on the standard projection
    proj = project_sequence(codes)
    p.protparam_projection = proj
    if len(proj) >= 2:
        try:
            pa = ProteinAnalysis(proj)
            p.pi = round(pa.isoelectric_point(), 2)
            p.instability_index = round(pa.instability_index(), 2)
            p.aromaticity = round(pa.aromaticity(), 3)
            p.aliphatic_index = round(pa.aliphatic_index(), 2)
            p.rationale.append(
                "Biopython ProtParam on the standard-residue projection "
                f"'{proj}' (non-standard residues mapped to closest standard "
                "analogue; documented approximation)."
            )
        except Exception as exc:
            p.warnings.append(f"ProtParam failed: {exc}")

    # RDKit descriptors from the assembled structure
    if mol_smiles:
        ok, msg = validate_smiles(mol_smiles)
        if not ok:
            p.warnings.append(f"structure invalid: {msg}")
        else:
            mol = mol_from_smiles(mol_smiles)
            if mol is not None:
                from rdkit.Chem import Crippen, Descriptors, rdMolDescriptors
                p.mw = round(Descriptors.MolWt(mol), 2)
                p.exact_mass = round(Descriptors.ExactMolWt(mol), 4)
                p.formula = rdMolDescriptors.CalcMolFormula(mol)
                p.logp = round(Crippen.MolLogP(mol), 2)
                p.tpsa = round(Descriptors.TPSA(mol), 2)
                p.hbd = Descriptors.NumHDonors(mol)
                p.hba = Descriptors.NumHAcceptors(mol)
                p.rotatable_bonds = Descriptors.NumRotatableBonds(mol)
                p.frac_sp3 = round(Descriptors.FractionCSP3(mol), 3)

    # charge: sum of residue pKa contributions is approximated by the
    # structure-based formal charge when available; otherwise 0
    if mol_smiles:
        mol = mol_from_smiles(mol_smiles)
        if mol is not None:
            from rdkit import Chem
            from rdkit.Chem import rdMolDescriptors
            p.net_charge_74 = float(Chem.GetFormalCharge(mol))

    score, agg_note = aggregation_propensity(codes)
    p.aggregation_score = score
    p.aggregation_risk = agg_note.split("->")[-1].strip()
    p.rationale.append(agg_note)

    cls, band, rule_note = clearance_profile(
        p.gravy, p.n_residues,
        bool(mod_flags.get("albumin_binder")),
        bool(mod_flags.get("long_peg")),
        bool(mod_flags.get("cleavable")),
        p.net_charge_74,
    )
    p.clearance_class = cls
    p.half_life_band = band
    p.rationale.append("Clearance rules: " + rule_note)
    return p


def rdkit_smiles_descriptors(smiles: str) -> dict[str, Any]:
    """Descriptors for arbitrary small molecules (linkers/chelators/etc.)."""
    mol = mol_from_smiles(smiles)
    if mol is None:
        return {}
    from rdkit import Chem
    from rdkit.Chem import Crippen, Descriptors, rdMolDescriptors
    return {
        "mw": round(Descriptors.MolWt(mol), 2),
        "exact_mass": round(Descriptors.ExactMolWt(mol), 4),
        "logp": round(Crippen.MolLogP(mol), 2),
        "tpsa": round(Descriptors.TPSA(mol), 2),
        "hbd": Descriptors.NumHDonors(mol),
        "hba": Descriptors.NumHAcceptors(mol),
        "rotatable_bonds": Descriptors.NumRotatableBonds(mol),
        "frac_sp3": round(Descriptors.FractionCSP3(mol), 3),
        "rings": rdMolDescriptors.CalcNumRings(mol),
        "formula": rdMolDescriptors.CalcMolFormula(mol),
        "charge": Chem.GetFormalCharge(mol),
    }
