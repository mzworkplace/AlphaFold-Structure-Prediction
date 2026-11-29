"""Real cheminformatics core: peptide/SMILES assembly, stereo validation,
conjugation chemistry, 2D depiction and 3D embedding - all via RDKit.

Every stereocentre is resolved empirically: both epimeric templates are built
and the tag whose CIP label matches the biochemically correct configuration is
kept (L-amino acids are S at C-alpha, L-Cys is R, L-Thr is 2S,3R, ...).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Iterable

from rdkit import Chem
from rdkit.Chem import AllChem, Descriptors, rdCIPLabeler, rdChemReactions, rdMolDescriptors
from rdkit.Chem.Draw import rdMolDraw2D

# ---------------------------------------------------------------------------
# Stereo helpers
# ---------------------------------------------------------------------------

_TAG_RE = re.compile(r"\[C(@+)H?\]")


def flip_stereo_tags(smiles: str) -> str:
    """Invert every tetrahedral chiral tag in a SMILES fragment."""

    def _flip(m: re.Match) -> str:
        return "[C@H]" if m.group(1) == "@@" else "[C@@H]"

    return _TAG_RE.sub(_flip, smiles or "")


def flip_tag(tag: str) -> str:
    return "@" if tag == "@@" else "@@"


def _cip_labels(mol: Chem.Mol, atom_indices: Iterable[int]) -> list[str]:
    mol = Chem.Mol(mol)
    rdCIPLabeler.AssignCIPLabels(mol)
    return [mol.GetAtomWithIdx(i).GetPropsAsDict().get("_CIPCode", "") for i in atom_indices]


def _center_labels(mol: Chem.Mol) -> list[str]:
    centers = Chem.FindMolChiralCenters(
        mol, includeUnassigned=True, useLegacyImplementation=False
    )
    if not centers:
        return []
    return _cip_labels(mol, [idx for idx, _ in centers])


def _probe_smiles(kind: str, sidechain: str | None, ca: str | None, cb: str | None) -> str | None:
    """Free-amino-acid probe used for CIP resolution."""
    if kind == "glycine":
        return "NCC(=O)O"
    if kind == "beta":
        return "NCCC(=O)O"
    if kind == "aib":
        return "CC(C)(N)C(=O)O"
    if kind == "proline":
        return f"N1CCC[C{ca}H]1C(=O)O"
    if kind == "hydroxyproline":
        return f"N1[C{ca}H](C(=O)O)C[C{cb}H](O)C1"
    if kind == "statine":
        return f"N[C{ca}H](CC(C)C)[C{cb}H](O)CC(=O)O"
    # alpha amino acid
    sc = f"({sidechain})" if sidechain else ""
    return f"N[C{ca}H]{sc}C(=O)O"


def resolve_residue_tags(
    kind: str, sidechain_tmpl: str | None, expected: list[str]
) -> tuple[str | None, str | None]:
    """Pick CA/CB chiral tags reproducing the expected CIP labels.

    ``sidechain_tmpl`` may contain ``{ctag}`` for the beta carbon (Thr, Ile ...).
    ``expected`` lists CIP labels in atom-index order (CA first, then CB, then
    any further side-chain centres).
    """
    if kind in ("glycine", "aib"):
        return None, None
    needs_cb = (sidechain_tmpl is not None and "{ctag}" in sidechain_tmpl) or kind in (
        "hydroxyproline",
        "statine",
    )
    for ca in ("@@", "@"):
        cb_iter: tuple[str | None, ...] = ("@@", "@") if needs_cb else (None,)
        for cb in cb_iter:
            sc = None
            if sidechain_tmpl:
                sc = sidechain_tmpl.replace("{ctag}", cb) if cb else sidechain_tmpl
            probe_smiles = _probe_smiles(kind, sc, ca, cb)
            if probe_smiles is None:
                continue
            probe = Chem.MolFromSmiles(probe_smiles)
            if probe is None:
                continue
            if _center_labels(probe) == list(expected):
                return ca, cb
    raise ValueError(
        f"could not resolve stereo tags for kind={kind!r} expected CIP {expected}"
    )


# ---------------------------------------------------------------------------
# Residue -> SMILES unit
# ---------------------------------------------------------------------------


@dataclass
class ResidueSpec:
    """One residue instance inside a candidate sequence."""

    code3: str
    d: bool = False
    n_methyl: bool = False
    row: dict = field(default_factory=dict, repr=False)


def residue_unit(spec: ResidueSpec) -> str:
    """Backbone unit with open N and carbonyl ends, e.g. ``N[C@@H](C)C(=O)``."""
    row = spec.row
    kind = row.get("backbone_kind") or row.get("kind") or "alpha"
    sidechain = row.get("sidechain") or None
    ca_tag = row.get("ca_tag") or "@@"
    cb_tag = row.get("cb_tag") or "@"
    nme = bool(spec.n_methyl or row.get("force_nme"))

    if kind == "glycine":
        return "N(C)CC(=O)" if nme else "NCC(=O)"
    if kind == "beta":  # beta-alanine: -NH-CH2-CH2-CO-
        return "N(C)CCC(=O)" if nme else "NCCC(=O)"
    if kind == "aib":
        return "NC(C)(C)C(=O)"
    if kind == "proline":
        if nme:
            return f"N1(C)CCC[C{ca_tag}H]1C(=O)"
        return f"N1CCC[C{ca_tag}H]1C(=O)"
    if kind == "hydroxyproline":
        core = f"N1[C{ca_tag}H](C(=O))C[C{cb_tag}H](O)C1"
        return f"N1(C)[C{ca_tag}H](C(=O))C[C{cb_tag}H](O)C1" if nme else core
    if kind == "statine":
        core = f"N[C{ca_tag}H](CC(C)C)[C{cb_tag}H](O)CC(=O)"
        return f"N(C)[C{ca_tag}H](CC(C)C)[C{cb_tag}H](O)CC(=O)" if nme else core
    sc = f"({sidechain})" if sidechain else ""
    n_tok = "N(C)" if nme else "N"
    return f"{n_tok}[C{ca_tag}H]{sc}C(=O)"


def free_aa_smiles(row: dict) -> str:
    """Neutral free amino-acid SMILES for the residue as stored (L form)."""
    kind = row.get("backbone_kind") or row.get("kind") or "alpha"
    sidechain = row.get("sidechain")
    ca_tag = row.get("ca_tag") or "@@"
    cb_tag = row.get("cb_tag") or "@"
    if kind == "glycine":
        return "NCC(=O)O"
    if kind == "beta":
        return "NCCC(=O)O"
    if kind == "aib":
        return "CC(C)(N)C(=O)O"
    if kind == "proline":
        return f"N1CCC[C{ca_tag}H]1C(=O)O"
    if kind == "hydroxyproline":
        return f"N1[C{ca_tag}H](C(=O)O)C[C{cb_tag}H](O)C1"
    if kind == "statine":
        return f"N[C{ca_tag}H](CC(C)C)[C{cb_tag}H](O)CC(=O)O"
    sc = f"({sidechain})" if sidechain else ""
    return f"N[C{ca_tag}H]{sc}C(=O)O"


# ---------------------------------------------------------------------------
# Sequence notation parser (motifs from the curated target database)
# ---------------------------------------------------------------------------

_ONE_LETTER = {
    "A": "Ala", "R": "Arg", "N": "Asn", "D": "Asp", "C": "Cys", "Q": "Gln",
    "E": "Glu", "G": "Gly", "H": "His", "I": "Ile", "L": "Leu", "K": "Lys",
    "M": "Met", "F": "Phe", "P": "Pro", "S": "Ser", "T": "Thr", "W": "Trp",
    "Y": "Tyr", "V": "Val",
}

_ALIAS = {
    "nal": "Nal", "2nal": "Nal", "3nal": "Nal3", "2-nal": "Nal", "3-nal": "Nal3", "cha": "Cha", "nle": "Nle",
    "orn": "Orn", "cit": "Cit", "aib": "Aib", "sta": "Sta", "hyp": "Hyp",
    "cpa": "Cpa", "bala": "bAla", "β-alanine": "bAla", "sarcosine": "Sar",
    "sar": "Sar", "aphhor": "AphHor", "aph(hor)": "AphHor",
    "aphcbm": "AphCbm", "aph(cbm)": "AphCbm", "trp(me)": "MeTrp",
}


@dataclass
class ParsedSequence:
    residues: list[ResidueSpec] = field(default_factory=list)
    nterm_acetyl: bool = False
    cterm_amide: bool = False
    ring_mode: str | None = None          # None | 'head_to_tail' | 'disulfide'
    ring_span: tuple[int, int] | None = None
    raw: str = ""
    notes: list[str] = field(default_factory=list)


def _token_to_spec(token: str, known_codes: set[str]) -> ResidueSpec:
    tok = token.strip()
    d_flag = False
    nme = False
    while True:
        if tok.upper().startswith("NME-"):
            nme, tok = True, tok[4:]
            continue
        if tok.upper().startswith("NME") and len(tok) > 3 and tok[3] not in "-(":
            nme, tok = True, tok[3:]
            continue
        if tok.upper().startswith("D-"):
            d_flag, tok = True, tok[2:]
            continue
        if len(tok) > 2 and tok[1] == "-" and tok[0] in "23" and tok[2].isalpha():
            tok = tok[2:]
            continue
        break
    key = tok.strip()
    code = _ALIAS.get(key.lower())
    if code is None:
        for c in known_codes:
            if c.lower() == key.lower():
                code = c
                break
    if code is None and len(key) == 1 and (key.upper() in _ONE_LETTER):
        code = _ONE_LETTER[key.upper()]
        d_flag = d_flag or key.islower()
    if code is None:
        raise KeyError(f"unknown residue token: {token!r}")
    return ResidueSpec(code3=code, d=d_flag, n_methyl=nme)


_PREFIX_TOKENS = {"NME", "D", "2", "3"}


def _merge_prefix_tokens(toks: list[str]) -> list[str]:
    """Re-join notation prefixes that were split on '-'.

    ``D-Phe`` written as ``['D','Phe']``, ``NMe-D-Orn`` as ``['NMe','D','Orn']``
    and ``2-Nal`` as ``['2','Nal']`` are merged back into single tokens.
    """
    out: list[str] = []
    i = 0
    while i < len(toks):
        tok = toks[i]
        if tok.upper() in _PREFIX_TOKENS and i + 1 < len(toks):
            part = tok
            i += 1
            while i + 1 < len(toks) and toks[i].upper() in _PREFIX_TOKENS:
                part += "-" + toks[i]
                i += 1
            part += "-" + toks[i]
            i += 1
            out.append(part)
        else:
            out.append(tok)
            i += 1
    return out


def _find_group_close(s: str, open_idx: int) -> int:
    depth = 0
    for i in range(open_idx, len(s)):
        if s[i] == "(":
            depth += 1
        elif s[i] == ")":
            depth -= 1
            if depth == 0:
                return i
    return -1


def _looks_one_letter(tok: str) -> bool:
    if len(tok) < 3:
        return False
    return all((c in _ONE_LETTER) or c.islower() for c in tok) and any(
        c.islower() for c in tok
    ) or (len(tok) >= 4 and all(c in _ONE_LETTER for c in tok))


def parse_sequence(text: str, known_codes: set[str]) -> ParsedSequence:
    """Parse curated motif notation, e.g.

    * ``D-Phe-c(Cys-Tyr-D-Trp-Lys-Thr-Cys)-Thr-NH2``  (disulfide-bridged)
    * ``cyclo(D-Tyr-NMe-D-Orn-Arg-2-Nal-Gly)``        (head-to-tail ring)
    * ``c(RGDfK)``                                    (one-letter ring)
    """
    raw = text
    s = text.strip()
    parsed = ParsedSequence(raw=raw)
    if not s:
        return parsed

    if s.upper().endswith("-NH2"):
        parsed.cterm_amide = True
        s = s[:-4].rstrip("-")
    if s.upper().startswith("AC-"):
        parsed.nterm_acetyl = True
        s = s[3:]

    ring_tokens: list[str] | None = None
    prefix_tokens: list[str] = []
    suffix_tokens: list[str] = []
    linear: list[str] = []

    m_cyclo = re.match(r"^cyclo\(", s, re.IGNORECASE)
    m_seg = re.search(r"(^|-)c\(", s, re.IGNORECASE)
    if m_cyclo:
        open_i = m_cyclo.end() - 1
        close_i = _find_group_close(s, open_i)
        if close_i < 0:
            raise ValueError(f"unbalanced cyclo() in {text!r}")
        inner = s[open_i + 1:close_i].strip("-")
        ring_tokens = [t for t in inner.split("-") if t]
        suffix = s[close_i + 1:].strip("-")
        suffix_tokens = [t for t in suffix.split("-") if t]
        s = ""
    elif m_seg:
        open_i = m_seg.end() - 1
        close_i = _find_group_close(s, open_i)
        if close_i < 0:
            raise ValueError(f"unbalanced c() in {text!r}")
        inner = s[open_i + 1:close_i]
        ring_tokens = [t for t in inner.split("-") if t]
        before = s[: m_seg.start()].strip("-")
        after = s[close_i + 1:].strip("-")
        prefix_tokens = [t for t in before.split("-") if t and t.lower() != "c"]
        suffix_tokens = [t for t in after.split("-") if t]
        s = ""

    if s:
        linear = _merge_prefix_tokens([t for t in s.split("-") if t])

    def add(toks: list[str]) -> None:
        for t in _merge_prefix_tokens(toks):
            if t.upper() == "AC":
                parsed.nterm_acetyl = True
                parsed.notes.append("N-terminal acetyl cap recorded")
                continue
            parsed.residues.append(_token_to_spec(t, known_codes))

    if len(linear) == 1 and _looks_one_letter(linear[0]):
        for ch in linear[0]:
            parsed.residues.append(_token_to_spec(ch, known_codes))
        linear = []
    add(linear)

    if ring_tokens is not None:
        if len(ring_tokens) == 1 and _looks_one_letter(ring_tokens[0]):
            ring_list = [_token_to_spec(ch, known_codes) for ch in ring_tokens[0]]
        else:
            ring_list = []
            for t in _merge_prefix_tokens(ring_tokens):
                if t.upper() == "AC":
                    parsed.nterm_acetyl = True
                    continue
                ring_list.append(_token_to_spec(t, known_codes))
        start = len(parsed.residues)
        parsed.residues.extend(ring_list)
        parsed.ring_span = (start, len(parsed.residues) - 1)
        n_cys = sum(1 for r in ring_list if r.code3 == "Cys")
        parsed.ring_mode = "disulfide" if n_cys >= 2 else "head_to_tail"
        add(prefix_tokens)
        add(suffix_tokens)
        if parsed.ring_mode == "head_to_tail":
            if prefix_tokens or suffix_tokens:
                parsed.notes.append(
                    "head-to-tail macrocycle spans the full sequence "
                    "(exocyclic flanks folded into the ring)"
                )
            if parsed.nterm_acetyl:
                parsed.nterm_acetyl = False
                parsed.notes.append(
                    "N-acetyl cap dropped: the alpha-amino group forms the macrocyclic amide"
                )
            if parsed.cterm_amide:
                parsed.cterm_amide = False
                parsed.notes.append(
                    "C-terminal amide flag consumed by the macrocyclic amide bond"
                )
    return parsed


# ---------------------------------------------------------------------------
# Peptide assembly
# ---------------------------------------------------------------------------


def _d_rows(row: dict) -> dict:
    out = dict(row)
    if out.get("ca_tag"):
        out["ca_tag"] = flip_tag(out["ca_tag"])
    if out.get("cb_tag"):
        out["cb_tag"] = flip_tag(out["cb_tag"])
    if out.get("sidechain"):
        out["sidechain"] = flip_stereo_tags(out["sidechain"])
    return out


def build_peptide(
    specs: list[ResidueSpec],
    rows_by_code: dict[str, dict],
    nterm_acetyl: bool = False,
    cterm_amide: bool = False,
    ring_mode: str | None = None,
    ring_span: tuple[int, int] | None = None,
) -> Chem.Mol:
    """Assemble a peptide from residue specs with explicit bond formation."""
    if not specs:
        raise ValueError("empty sequence")
    units: list[str] = []
    for sp in specs:
        if sp.code3 not in rows_by_code:
            raise KeyError(f"residue {sp.code3} not in amino-acid database")
        row = _d_rows(rows_by_code[sp.code3]) if sp.d else dict(rows_by_code[sp.code3])
        row["force_nme"] = bool(sp.n_methyl)
        units.append(residue_unit(ResidueSpec(sp.code3, sp.d, sp.n_methyl, row)))

    if ring_mode == "head_to_tail":
        # SMILES-level ring closure: digit 9 on first N and last carbonyl
        smi = "".join(units)
        if not smi.startswith("N"):
            raise ValueError("head-to-tail ring requires free N-terminus")
        smi = "N9" + smi[1:]
        if not smi.endswith("C(=O)"):
            raise ValueError("unexpected unit termination")
        smi = smi[: -len("C(=O)")] + "C9(=O)"
        mol = Chem.MolFromSmiles(smi)
        if mol is None:
            raise ValueError(f"assembled cyclic peptide SMILES invalid: {smi}")
        Chem.SanitizeMol(mol)
        return mol

    smi = "".join(units)
    if nterm_acetyl:
        smi = "CC(=O)" + smi
    smi += "N" if cterm_amide else "O"
    mol = Chem.MolFromSmiles(smi)
    if mol is None:
        raise ValueError(f"assembled peptide SMILES invalid: {smi}")

    if ring_mode == "disulfide":
        mol = _close_disulfide(mol)
    elif ring_mode is not None:
        raise ValueError(f"unknown ring mode {ring_mode}")
    return mol


def _close_disulfide(mol: Chem.Mol) -> Chem.Mol:
    rw = Chem.RWMol(mol)
    # Cys side-chain sulfur: sulfur with exactly one heavy neighbour
    s_atoms = [
        a.GetIdx()
        for a in rw.GetAtoms()
        if a.GetSymbol() == "S" and a.GetDegree() == 1
    ]
    if len(s_atoms) < 2:
        raise ValueError("disulfide bridge requires two free cysteine thiols")
    rw.AddBond(s_atoms[0], s_atoms[1], Chem.BondType.SINGLE)
    for i in s_atoms[:2]:
        rw.GetAtomWithIdx(i).SetNumExplicitHs(0)
        rw.GetAtomWithIdx(i).SetNoImplicit(False)
    out = rw.GetMol()
    Chem.SanitizeMol(out)
    return out


# ---------------------------------------------------------------------------
# Conjugation via real reaction templates
# ---------------------------------------------------------------------------

# Mapped amide coupling: acid + amine -> amide + (water leaves).
# Atom maps are REQUIRED so RDKit joins the two reactant molecules
# instead of emitting the bare product fragment.
_AMIDE_RXN = rdChemReactions.ReactionFromSmarts(
    "[CX3:1](=[OX1:2])[OX2H1:3].[NX3;H1,H2;!$(N-C=O):4]"
    ">>[CX3:1](=[OX1:2])[NX3:4]"
)


def couple_amide(acid_mol: Chem.Mol, amine_mol: Chem.Mol) -> Chem.Mol | None:
    """Form one amide bond between free carboxylic acid and free amine."""
    for order in ((acid_mol, amine_mol), (amine_mol, acid_mol)):
        try:
            products = _AMIDE_RXN.RunReactants(order)
        except Exception:
            continue
        best = None
        for prod in products:
            m = prod[0]
            try:
                Chem.SanitizeMol(m)
            except Exception:
                continue
            m = Chem.RemoveHs(m)
            if best is None or Descriptors.MolWt(m) > Descriptors.MolWt(best):
                best = m
        if best is not None:
            return best
    return None


def couple_sequence(*mols: Chem.Mol) -> Chem.Mol | None:
    """Chain-couple molecules pairwise via amide bonds (left to right)."""
    current: Chem.Mol | None = None
    for m in mols:
        if current is None:
            current = m
            continue
        joined = couple_amide(current, m)
        if joined is None:
            joined = couple_amide(m, current)
        if joined is None:
            return None
        current = joined
    return current


# ---------------------------------------------------------------------------
# Validation / depiction / 3D
# ---------------------------------------------------------------------------


def validate_smiles(smiles: str) -> tuple[bool, str]:
    if smiles is None or str(smiles).strip() == "":
        return True, ""
    try:
        mol = Chem.MolFromSmiles(str(smiles))
    except Exception as exc:
        return False, str(exc)
    if mol is None:
        return False, "RDKit could not parse SMILES"
    try:
        Chem.SanitizeMol(mol)
    except Exception as exc:
        return False, f"sanitisation failed: {exc}"
    return True, "ok"


def mol_from_smiles(smiles: str) -> Chem.Mol | None:
    if not smiles:
        return None
    mol = Chem.MolFromSmiles(smiles)
    if mol is not None:
        Chem.SanitizeMol(mol)
    return mol


def svg_2d(smiles: str, width: int = 440, height: int = 330, legend: str = "") -> str:
    """Crisp 2D depiction as SVG (RDKit MolDraw2DSVG)."""
    mol = mol_from_smiles(smiles)
    if mol is None:
        return "<svg xmlns='http://www.w3.org/2000/svg'></svg>"
    drawer = rdMolDraw2D.MolDraw2DSVG(width, height)
    drawer.drawOptions().addStereoAnnotation = True
    drawer.drawOptions().clearBackground = False
    drawer.DrawMolecule(mol, legend=legend)
    drawer.FinishDrawing()
    return drawer.GetDrawingText().replace("svg:", "")


def embed_3d(smiles: str, seed: int = 0xF00D, minimize: bool = True) -> Chem.Mol | None:
    """Real 3D coordinates: ETKDGv3 distance geometry + MMFF94s minimisation."""
    mol = mol_from_smiles(smiles)
    if mol is None:
        return None
    mol = Chem.AddHs(mol)
    params = AllChem.ETKDGv3()
    params.randomSeed = seed
    params.useRandomCoords = True
    params.maxIterations = 200
    params.enforceChirality = True
    status = AllChem.EmbedMolecule(mol, params)
    if status != 0:
        params.enforceChirality = False
        status = AllChem.EmbedMolecule(mol, params)
    if status != 0:
        return None
    if minimize:
        try:
            AllChem.MMFFOptimizeMolecule(mol, maxIters=400)
        except Exception:
            try:
                AllChem.UFFOptimizeMolecule(mol, maxIters=400)
            except Exception:
                pass
    return mol


def molblock_3d(smiles: str, seed: int = 0xF00D) -> str:
    mol = embed_3d(smiles, seed=seed)
    if mol is None:
        return ""
    return Chem.MolToMolBlock(mol)


def sdf_block(
    smiles: str, name: str = "", props: dict | None = None, seed: int = 0xF00D
) -> str:
    mol = embed_3d(smiles, seed=seed)
    if mol is None:
        mol = mol_from_smiles(smiles)
    if mol is None:
        return ""
    if name:
        mol.SetProp("_Name", name)
    if props:
        for k, v in props.items():
            mol.SetProp(str(k), str(v))
    return Chem.MolToMolBlock(mol) + "$$$$\n"


def formula(smiles: str) -> str:
    mol = mol_from_smiles(smiles)
    return "" if mol is None else rdMolDescriptors.CalcMolFormula(mol)
