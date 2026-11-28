"""Intelligent peptide & radiopharmaceutical design engine.

The engine is a transparent scientific puzzle-solver: it selects targets from
the curated oncology database, derives candidate sequences from reference
motifs through documented medicinal-chemistry transformations, assembles
peptide + linker + chelator conjugates with real RDKit reaction chemistry and
ranks everything with a fully explained composite score.

No black boxes: every score component and every structural choice is returned
as structured, human-readable rationale text.
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field
from typing import Any

from rdkit import Chem

from .chem import (
    ResidueSpec,
    build_peptide,
    parse_sequence,
    validate_smiles,
)
from .db import Database
from .descriptors import peptide_profile, rdkit_smiles_descriptors

# Composite score weights (displayed to the user)
WEIGHTS = {
    "specificity": 0.30,
    "pharmacophore": 0.25,
    "stability": 0.15,
    "pk": 0.15,
    "synthesizability": 0.15,
}

# Preferred diagnostic / therapeutic radionuclides per application
ISOTOPES = {
    "Diagnostic": ["68Ga", "99mTc", "18F", "64Cu", "89Zr", "111In"],
    "Therapeutic": ["177Lu", "90Y", "225Ac", "212Pb"],
    "Theranostic": ["68Ga", "177Lu", "225Ac", "64Cu", "203Pb", "212Pb", "111In"],
}

# Matched imaging/therapy pairs (theranostic rationale)
MATCHED_PAIRS = [
    ("68Ga", "177Lu", "DOTA", "clinical standard pair (DOTATATE/PSMA)"),
    ("68Ga", "225Ac", "DOTA/Macropa", "alpha-therapy extension of Ga imaging"),
    ("64Cu", "67Cu", "NOTA/NODAGA", "copper matched pair"),
    ("203Pb", "212Pb", "PSC", "lead SPECT/alpha matched pair"),
    ("111In", "177Lu", "DTPA/DOTA", "indium SPECT/therapy pair"),
]

# Isotope -> preferred chelators (ordered)
CHELATOR_PREF = {
    "68Ga": ["DOTA", "NOTA", "NODAGA", "DOTA-GA"],
    "177Lu": ["DOTA", "DOTA-GA"],
    "90Y": ["DOTA"],
    "225Ac": ["Macropa", "DOTA", "DOTA-GA"],
    "212Pb": ["PSC"],
    "203Pb": ["PSC"],
    "99mTc": ["HYNIC"],
    "64Cu": ["NOTA", "NODAGA"],
    "67Cu": ["NOTA", "NODAGA"],
    "18F": ["NOTA"],
    "89Zr": ["DFO"],
    "111In": ["DTPA", "NOTA", "NODAGA"],
}

_STANDARD_1 = set("ARNDCEQGHILKMFPSTWYV")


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


def _assemble_construct(core: Chem.Mol, linker_row: dict | None,
                        chelator_row: dict | None) -> tuple[Chem.Mol | None, str]:
    """Attach linker and/or chelator to a core structure via real amide
    couplings, trying every chemically sensible order until one works.

    Returns (product, note). product is None when no complementary
    acid/amine handle pairing exists between the components.
    """
    from .chem import couple_amide

    parts: list[tuple[str, Chem.Mol]] = [("core", core)]
    if linker_row and linker_row.get("smiles"):
        lm = Chem.MolFromSmiles(linker_row["smiles"])
        if lm is None:
            return None, f"linker {linker_row.get('name')} SMILES invalid"
        parts.append(("linker", lm))
    if chelator_row and chelator_row.get("smiles"):
        cm = Chem.MolFromSmiles(chelator_row["smiles"])
        if cm is None:
            return None, f"chelator {chelator_row.get('name')} SMILES invalid"
        parts.append(("chelator", cm))
    if len(parts) == 1:
        return core, "core only (no conjugation required)"

    def heavy(m: Chem.Mol) -> int:
        return m.GetNumHeavyAtoms()

    target_heavy = sum(heavy(m) for _, m in parts) - (len(parts) - 1)
    # each amide bond formation releases H2O -> one heavy atom less

    def ok(prod: Chem.Mol | None) -> bool:
        if prod is None:
            return False
        h = heavy(prod)
        return target_heavy - 1 <= h <= target_heavy + 1 and h > heavy(core)

    def join(a: Chem.Mol, b: Chem.Mol) -> Chem.Mol | None:
        return couple_amide(a, b) or couple_amide(b, a)

    core = parts[0][1]
    linker_mol = parts[1][1] if len(parts) >= 2 else None
    chel_mol = parts[2][1] if len(parts) >= 3 else None

    if linker_mol is None and chel_mol is None:
        return core, "core only (no conjugation required)"

    if chel_mol is None:  # core + linker only
        prod = join(core, linker_mol)
        if ok(prod):
            return prod, "assembled via core <-> linker"
        return None, ("no complementary acid/amine handles between core "
                      "and linker")

    if linker_mol is None:  # core + chelator only
        prod = join(core, chel_mol)
        if ok(prod):
            return prod, "assembled via core <-> chelator"
        return None, ("no complementary acid/amine handles between core "
                      "and chelator")

    # three components: try every chemically sensible order
    attempts: list[tuple[str, Chem.Mol | None]] = []
    a = join(core, linker_mol)
    if a is not None:
        attempts.append(("core-linker, then chelator", join(a, chel_mol)))
    b = join(linker_mol, chel_mol)
    if b is not None:
        attempts.append(("linker-chelator, then core", join(core, b)))
    c = join(core, chel_mol)
    if c is not None:
        attempts.append(("core-chelator, then linker", join(c, linker_mol)))
    for label, prod in attempts:
        if ok(prod):
            return prod, f"assembled via {label}"
    if not attempts:
        return None, ("no complementary acid/amine handles among "
                      "core/linker/chelator")
    return None, ("coupling orders attempted but final composition check "
                  "failed: " + "; ".join(l for l, _ in attempts))


class DesignEngine:
    """Rule-based, literature-grounded candidate generator & ranker."""

    def __init__(self, db: Database):
        self.db = db

    # ------------------------------------------------------------------
    # target selection
    # ------------------------------------------------------------------
    def select_targets(self, req: DesignRequest) -> list[dict[str, Any]]:
        """Rank receptors for the indication/application with rationale."""
        rows = self.db.targets_for(req.cancer, req.subtype)
        app = req.application
        mech = req.mechanism.lower()
        selected = []
        for r in rows:
            tags = [t.strip() for t in (r["suitability"] or "").split(",") if t.strip()]
            app_fit = 1.0 if app in tags else 0.6
            mech_fit = 1.0
            if r["mechanism"] and r["mechanism"] != "small_molecule":
                if r["mechanism"] == mech:
                    mech_fit = 1.0
                elif r["mechanism"] in ("both",):
                    mech_fit = 0.95
                else:
                    mech_fit = 0.75
            motif_bonus = 1.0 if r["motif_sequence"] else (
                0.85 if r["motif_name"] else 0.55
            )
            score = float(r["specificity"] or 0.0) * app_fit * mech_fit * motif_bonus
            why = (
                f"specificity {r['specificity']:.2f} (curated); "
                f"application fit {'direct' if app_fit == 1.0 else 'indirect'} "
                f"({r['suitability']}); mechanism {r['mechanism'] or 'n/a'} vs "
                f"requested {req.mechanism.lower()}"
                + ("; reference motif available" if r["motif_sequence"] else
                   "; no curated linear peptide motif - routed to pharmacophore mode"
                   if r["motif_name"] else "; no motif - informational only")
            )
            selected.append({**r, "selection_score": round(score, 4), "why": why})
        selected.sort(key=lambda x: -x["selection_score"])
        return selected

    # ------------------------------------------------------------------
    # variant generation
    # ------------------------------------------------------------------
    def _base_variants(self, parsed, req: DesignRequest, rng: random.Random):
        """Enumerate modification variants of a parsed reference motif."""
        n = len(parsed.residues)
        high = req.stability.lower().startswith("high")
        variants: list[dict[str, Any]] = []

        def add(**kw):
            kw.setdefault("d_pos", ())
            kw.setdefault("nme_pos", ())
            kw.setdefault("amidate", parsed.cterm_amide)
            kw.setdefault("acetylate", parsed.nterm_acetyl)
            kw.setdefault("ring", parsed.ring_mode)
            kw.setdefault("subs", {})
            variants.append(kw)

        # baseline (reference motif as published)
        add(tag="reference")
        if not high:
            # standard stability: modest edits only
            add(tag="C-amidated", amidate=True) if not parsed.cterm_amide and not (
                parsed.ring_mode == "head_to_tail"
            ) else None
            return variants

        # ---- High metabolic stability transformation library ----------
        # 1) terminal D-inversion (aminopeptidase / carboxypeptidase shield)
        d_set: tuple = (0,)
        add(tag="D-cap (N-term)", d_pos=d_set)
        if n > 5:
            add(tag="D-cap (both termini)", d_pos=(0, n - 1))
        # 2) N-methylation at scissile bonds after bulky hydrophobics
        #    (chymotrypsin-like sites: bond i|n+1 after F/Y/W/L/M)
        sites = [i + 1 for i in range(n - 1)
                 if _code_of(parsed.residues[i]) in {"F", "Y", "W", "L", "M", "Cha", "Nal"}]
        sites = [p for p in sites if p < n]
        if sites:
            k = min(len(sites), max(1, n // 4))
            chosen = sorted(rng.sample(sites, k))[:3]
            add(tag=f"N-Me at {','.join(str(c + 1) for c in chosen)}",
                nme_pos=tuple(chosen))
            if len(sites) > 1 and n > 6:
                add(tag="D-cap + N-Me", d_pos=(0,), nme_pos=tuple(chosen))
        # 3) backbone cyclisation for linear motifs
        if parsed.ring_mode is None and n >= 6:
            has_cys = sum(1 for r in parsed.residues if r.code3 == "Cys") >= 2
            if has_cys:
                add(tag="disulfide-cyclised", ring="disulfide")
            elif n >= 8:
                add(tag="head-to-tail macrocycle", ring="head_to_tail")
        # 4) residue substitutions (Met->Nle oxidation shield; Ala->Aib helix lock)
        if any(r.code3 == "Met" for r in parsed.residues):
            pos = next(i for i, r in enumerate(parsed.residues) if r.code3 == "Met")
            add(tag="Met->Nle", subs={pos: "Nle"})
        if any(r.code3 == "Ala" for r in parsed.residues) and n >= 5:
            ala_pos = [i for i, r in enumerate(parsed.residues) if r.code3 == "Ala"]
            pos = ala_pos[len(ala_pos) // 2]
            add(tag="Ala->Aib", subs={pos: "Aib"})
        if any(r.code3 == "Phe" for r in parsed.residues):
            pos = next(i for i, r in enumerate(parsed.residues) if r.code3 == "Phe")
            add(tag="Phe->Cha", subs={pos: "Cha"})
        # 5) combos
        if variants:
            ref = variants[0]
            add(tag="D-cap + macrocycle + amidated",
                d_pos=(0,), ring="head_to_tail" if parsed.ring_mode is None else parsed.ring_mode,
                amidate=True)
            _ = ref
        # N-acetyl on linear non-amidated sequences (extra end protection)
        if parsed.ring_mode is None and not parsed.nterm_acetyl:
            add(tag="N-acetyl", acetylate=True)
        return variants

    # ------------------------------------------------------------------
    def _apply_variant(self, parsed, variant: dict, req: DesignRequest,
                       rows_by_code: dict[str, dict]) -> tuple[list[ResidueSpec], list[str]]:
        specs: list[ResidueSpec] = []
        mods: list[str] = []
        d_pos = set(variant.get("d_pos") or ())
        nme_pos = set(variant.get("nme_pos") or ())
        subs = dict(variant.get("subs") or {})
        for i, sp in enumerate(parsed.residues):
            code = subs.get(i, sp.code3)
            d = sp.d or (i in d_pos)
            nme = sp.n_methyl or (i in nme_pos)
            if i in subs:
                mods.append(f"residue {i + 1}: {sp.code3}->{code}")
            if i in d_pos and not sp.d:
                mods.append(f"residue {i + 1}: D-configuration (protease shield)")
            if i in nme_pos and not sp.n_methyl:
                mods.append(f"residue {i + 1}: N-methylation (blocks endopeptidase cleavage)")
            specs.append(ResidueSpec(code3=code, d=d, n_methyl=nme))
        if variant.get("amidate") and not parsed.cterm_amide:
            mods.append("C-terminal amidation (carboxypeptidase resistance)")
        if variant.get("acetylate") and not parsed.nterm_acetyl:
            mods.append("N-terminal acetylation (aminopeptidase resistance)")
        if variant.get("ring") and variant.get("ring") != parsed.ring_mode:
            mods.append(f"backbone cyclisation: {variant['ring']}")
        elif variant.get("ring") == "disulfide":
            mods.append("disulfide bridge (metabolic constraint)")
        elif variant.get("ring") == "head_to_tail":
            mods.append("head-to-tail macrocycle (metabolic constraint)")
        if req.length and len(specs) != req.length:
            specs = self._resize(specs, req.length)
            mods.append(f"length adjusted to {req.length} residues")
        return specs, mods

    @staticmethod
    def _resize(specs: list[ResidueSpec], target: int) -> list[ResidueSpec]:
        if target <= 0:
            return specs
        if len(specs) > target:
            # trim termini preferentially (keep core pharmacophore)
            while len(specs) > target:
                if len(specs) - 1 >= target:
                    specs.pop(0) if len(specs) > target + 1 else specs.pop()
                else:
                    break
        while len(specs) < target:
            # extend with Gly (flexible, hydrophilic spacer residue)
            specs.insert(0, ResidueSpec("Gly"))
        return specs

    # ------------------------------------------------------------------
    # assembly of full construct
    # ------------------------------------------------------------------
    def _linkers_ordered(self, req: DesignRequest) -> list[dict]:
        """Ranked linker candidates for the requested PK profile."""
        if req.construct == "Bare Peptide Only":
            return []
        long_hl = req.half_life.lower().startswith("long")
        if long_hl:
            roles = ["albumin_binding", "hydrophilic_shield", "cleavable",
                     "renal_clearance"]
        else:
            roles = ["renal_clearance", "tbr_booster", "hydrophilic_shield",
                     "albumin_binding"]
        ordered: list[dict] = []
        seen: set[str] = set()
        for role in roles:
            rows = self.db.linkers_where(pk_role=role) or []
            rows.sort(key=lambda r: (
                0 if (r.get("application") or "") in (req.application, "Theranostic") else 1,
                abs(float(r.get("logp") or 0.0)) if not long_hl
                else -abs(float(r.get("logp") or 0.0)),
            ))
            for r in rows:
                if r["name"] not in seen:
                    seen.add(r["name"])
                    ordered.append(r)
        return ordered

    def _pick_linker(self, req: DesignRequest) -> dict | None:
        rows = self._linkers_ordered(req)
        return rows[0] if rows else None

    def _pick_chelator(self, req: DesignRequest, isotope: str | None) -> dict | None:
        if req.construct == "Bare Peptide Only":
            return None
        app = req.application
        if isotope:
            # preference order for this isotope, filtered by availability
            pref = CHELATOR_PREF.get(isotope, [])
            all_rows = self.db.chelators_for(isotope=None, application=None)
            by_name = {r["name"]: r for r in all_rows}
            for name in pref:
                for key in by_name:
                    if key.startswith(name) or name in key:
                        return by_name[key]
            rows = self.db.chelators_for(isotope=isotope, application=app)
            if rows:
                return rows[0]
        rows = self.db.chelators_for(application=app)
        return rows[0] if rows else None

    def _pick_isotope(self, req: DesignRequest, chelator: dict | None) -> tuple[str | None, str | None]:
        if req.construct == "Bare Peptide Only":
            return None, None
        allowed = ISOTOPES.get(req.application, ISOTOPES["Theranostic"])
        chel_iso = []
        if chelator:
            chel_iso = [i.strip() for i in (chelator.get("isotopes") or "").split(",") if i.strip()]
        if req.application == "Theranostic" and chelator:
            for img, thp, ch_name, note in MATCHED_PAIRS:
                if ch_name.split("/")[0] in (chelator.get("name") or "") or (
                    chelator.get("name") or ""
                ).startswith(ch_name.split("/")[0]) or any(
                    c in chelator.get("name", "") for c in ch_name.split("/")
                ):
                    if img in chel_iso or thp in chel_iso:
                        return img, f"{img}/{thp} - {note}"
            # generic: any imaging + any therapy isotope supported by chelator
            imgs = [i for i in chel_iso if i in ISOTOPES["Diagnostic"]]
            thps = [i for i in chel_iso if i in ISOTOPES["Therapeutic"]]
            if imgs and thps:
                return imgs[0], f"{imgs[0]}/{thps[0]} - matched pair supported by {chelator['name']}"
            if chel_iso:
                return chel_iso[0], None
        # Diagnostic / Therapeutic: first allowed isotope the chelator supports
        for iso in allowed:
            if not chel_iso or iso in chel_iso:
                if chel_iso and iso in chel_iso:
                    return iso, None
        if chel_iso:
            return chel_iso[0], None
        return allowed[0], None

    # ------------------------------------------------------------------
    # scoring
    # ------------------------------------------------------------------
    def _score(self, target: dict, parsed, variant: dict, req: DesignRequest,
               linker: dict | None, chelator: dict | None,
               n_res: int, codes: list[str], conjugated: bool) -> dict[str, float]:
        # 1) target specificity
        tags = [t.strip() for t in (target["suitability"] or "").split(",")]
        app_fit = 1.0 if req.application in tags else 0.6
        s_spec = float(target["specificity"]) * app_fit

        # 2) pharmacophore / mechanism / length fit
        mech_req = req.mechanism.lower()
        mech = (target.get("mechanism") or "").lower()
        if mech in ("", "small_molecule"):
            mech_fit = 0.8
        elif mech == mech_req:
            mech_fit = 1.0
        elif mech == "both":
            mech_fit = 0.95
        else:
            mech_fit = 0.55
        if req.length:
            opt = req.length
            length_fit = max(0.0, 1.0 - abs(n_res - opt) / max(opt, 1))
        else:
            length_fit = 1.0
        s_pharm = mech_fit * (0.6 + 0.4 * length_fit)

        # 3) stability alignment
        n_d = sum(1 for sp in variant.get("d_pos") or () ) + sum(
            1 for r in parsed.residues if r.d)
        n_nme = len(variant.get("nme_pos") or ()) + sum(
            1 for r in parsed.residues if r.n_methyl)
        cyclic = 1.0 if (variant.get("ring") or parsed.ring_mode) else 0.0
        amid = 1.0 if (variant.get("amidate") or parsed.cterm_amide) else 0.0
        acetyl = 1.0 if (variant.get("acetylate") or parsed.nterm_acetyl) else 0.0
        denom = max(1, n_res)
        mod_index = min(1.0, 0.35 * (n_d / denom) + 0.30 * (n_nme / denom)
                        + 0.15 * cyclic + 0.10 * amid + 0.10 * acetyl)
        # scale modification counts: D at termini counts strongly
        n_d_eff = min(2, n_d)
        mod_index = min(1.0, 0.30 * (n_d_eff / 2) + 0.30 * min(1.0, n_nme / 3)
                        + 0.15 * cyclic + 0.15 * amid + 0.10 * acetyl)
        if req.stability.lower().startswith("high"):
            s_stab = 0.30 + 0.70 * mod_index
        else:
            s_stab = 1.0 - 0.20 * max(0.0, mod_index - 0.5)

        # 4) PK / half-life alignment
        long_hl = req.half_life.lower().startswith("long")
        if linker is None:
            s_pk = 1.0 if not long_hl else 0.35
        else:
            role = linker.get("pk_role") or ""
            if long_hl:
                if role == "albumin_binding":
                    s_pk = 1.0
                elif role == "hydrophilic_shield":
                    s_pk = 0.85
                elif role == "cleavable":
                    s_pk = 0.8
                else:
                    s_pk = 0.35
            else:
                if role in ("renal_clearance", "tbr_booster"):
                    s_pk = 1.0
                elif role == "hydrophilic_shield":
                    s_pk = 0.7
                elif role == "albumin_binding":
                    s_pk = 0.3
                else:
                    s_pk = 0.6

        # 5) synthesizability / solubility
        s_synth = 1.0
        if n_res > 15:
            s_synth -= min(0.30, 0.03 * (n_res - 15))
        nonstd = sum(1 for c in codes if c not in _STANDARD_1
                     and c not in {"Gly", "Ala", "Arg", "Asn", "Asp", "Cys", "Gln",
                                   "Glu", "His", "Ile", "Leu", "Lys", "Met", "Phe",
                                   "Pro", "Ser", "Thr", "Trp", "Tyr", "Val"})
        if nonstd > 4:
            s_synth -= 0.08 * (nonstd - 4)
        if conjugated:
            s_synth -= 0.04  # extra coupling + purification step
        if cyclic_head := (variant.get("ring") == "head_to_tail" or (
                parsed.ring_mode == "head_to_tail")):
            if n_res > 14:
                s_synth -= 0.10
        s_synth = max(0.2, s_synth)

        composite = (
            WEIGHTS["specificity"] * s_spec
            + WEIGHTS["pharmacophore"] * s_pharm
            + WEIGHTS["stability"] * s_stab
            + WEIGHTS["pk"] * s_pk
            + WEIGHTS["synthesizability"] * s_synth
        )
        return {
            "specificity": round(s_spec, 3),
            "pharmacophore": round(s_pharm, 3),
            "stability": round(s_stab, 3),
            "pk": round(s_pk, 3),
            "synthesizability": round(s_synth, 3),
            "composite": round(composite, 4),
        }

    # ------------------------------------------------------------------
    # main entry
    # ------------------------------------------------------------------
    def design(self, req: DesignRequest) -> dict[str, Any]:
        rng = random.Random(req.seed)
        rows_by_code = self.db.amino_acid_map()
        known_codes = set(rows_by_code)
        targets = self.select_targets(req)
        targets_with_motif = [t for t in targets if t.get("motif_sequence")]
        targets_pharm = [t for t in targets if t.get("motif_name") and not t.get("motif_sequence")]

        linker_choices = self._linkers_ordered(req)
        candidates: list[Candidate] = []
        errors: list[str] = []

        # ---- peptide candidates from reference motifs -------------------
        for t in targets_with_motif:
            if len(candidates) >= req.n_candidates * 3:
                break
            try:
                parsed = parse_sequence(t["motif_sequence"], known_codes)
            except Exception as exc:
                errors.append(f"{t['motif_name']}: sequence parse failed ({exc})")
                continue
            variants = self._base_variants(parsed, req, rng)
            for variant in variants:
                if len(candidates) >= req.n_candidates * 3:
                    break
                try:
                    specs, mods = self._apply_variant(parsed, variant, req, rows_by_code)
                    if not specs:
                        continue
                    ring = variant.get("ring") or parsed.ring_mode
                    mol = build_peptide(
                        specs, rows_by_code,
                        nterm_acetyl=bool(variant.get("acetylate")) and ring != "head_to_tail",
                        cterm_amide=bool(variant.get("amidate")) and ring != "head_to_tail",
                        ring_mode=ring,
                        ring_span=(0, len(specs) - 1) if ring else None,
                    )
                    peptide_smiles = Chem.MolToSmiles(mol)
                except Exception as exc:
                    errors.append(f"{t['motif_name']}/{variant.get('tag')}: {exc}")
                    continue

                codes = [sp.code3 for sp in specs]
                # --- construct assembly (handle-aware, real couplings) ---
                iso, pair = self._pick_isotope(req, self._pick_chelator(req, None))
                chelator = self._pick_chelator(req, iso)
                iso, pair = self._pick_isotope(req, chelator)
                conjugate_smiles = ""
                conj_error = None
                linker_used: dict | None = None
                if req.construct != "Bare Peptide Only":
                    # try ranked linkers until one couples successfully
                    attempts = linker_choices[:4] or ([None] if not chelator else [])
                    for cand_linker in attempts:
                        conj, note = _assemble_construct(mol, cand_linker, chelator)
                        if conj is not None:
                            conjugate_smiles = Chem.MolToSmiles(conj)
                            linker_used = cand_linker
                            conj_error = None
                            break
                        conj_error = note
                    else:
                        if not attempts:
                            conj_error = "no linker/chelator rows available"
                else:
                    conj_error = None
                notes_err = None
                linker = linker_used

                scores = self._score(t, parsed, variant, req, linker, chelator,
                                     len(specs), codes,
                                     conjugated=bool(conjugate_smiles))
                profile = peptide_profile(
                    codes, conjugate_smiles or peptide_smiles,
                    kd_map={k: v.get("hydrophobicity") for k, v in rows_by_code.items()
                            if v.get("hydrophobicity") is not None},
                    mod_flags={
                        "albumin_binder": bool(linker and linker.get("pk_role") == "albumin_binding"),
                        "long_peg": bool(linker and linker.get("pk_role") == "hydrophilic_shield"),
                        "cleavable": bool(linker and linker.get("pk_role") == "cleavable"),
                    },
                )
                cand = Candidate(
                    kind="peptide",
                    receptor=t["receptor"],
                    motif_name=t["motif_name"] or "",
                    sequence=_display_sequence(specs, mods, ring),
                    codes=codes,
                    modifications=mods,
                    mechanism=t.get("mechanism") or req.mechanism,
                    linker=(linker or {}).get("name", ""),
                    chelator=(chelator or {}).get("name", ""),
                    isotope=iso or "",
                    isotope_pair=pair or "",
                    smiles=peptide_smiles,
                    conjugate_smiles=conjugate_smiles or peptide_smiles,
                    scores=scores,
                )
                cand.rationale = self._rationale(t, req, variant, parsed, cand,
                                                 linker, chelator, iso, pair, profile)
                cand.descriptors = _profile_dict(profile)
                if conj_error:
                    cand.notes.append(f"Conjugation note: {conj_error}")
                if notes_err:
                    cand.notes.append(notes_err)
                candidates.append(cand)

        # ---- small-molecule pharmacophore candidates -------------------
        if len(candidates) < req.n_candidates and targets_pharm:
            smi_rows = [dict(r) for r in self.db.conn.execute(
                "SELECT * FROM small_molecules")]
            for t in targets_pharm:
                match = [r for r in smi_rows
                         if (r.get("target") or "").lower() in (t["receptor"] or "").lower()
                         or (t["receptor"] or "").lower() in (r.get("target") or "").lower()]
                if not match:
                    continue
                pharma = match[0]
                if not pharma.get("smiles"):
                    continue
                iso, pair = (None, None)
                chelator = None
                if req.construct != "Bare Peptide Only":
                    chelator = self._pick_chelator(req, None)
                    iso, pair = self._pick_isotope(req, chelator)
                conjugate = ""
                core = Chem.MolFromSmiles(pharma["smiles"])
                if core is not None and req.construct != "Bare Peptide Only":
                    for cand_linker in (linker_choices[:4] or [None]):
                        conj, _note = _assemble_construct(core, cand_linker, chelator)
                        if conj is not None:
                            conjugate = Chem.MolToSmiles(conj)
                            linker = cand_linker
                            break
                elif core is not None:
                    conjugate = ""
                scores = {
                    "specificity": round(float(t["specificity"]) * (
                        1.0 if req.application in [x.strip() for x in t["suitability"].split(",")] else 0.6), 3),
                    "pharmacophore": 0.9,
                    "stability": 0.85,
                    "pk": 1.0 if req.half_life.lower().startswith("short") else 0.7,
                    "synthesizability": 0.9,
                }
                scores["composite"] = round(sum(WEIGHTS[k] * scores[k] for k in WEIGHTS), 4)
                desc = rdkit_smiles_descriptors(conjugate or pharma["smiles"])
                cand = Candidate(
                    kind="small_molecule",
                    receptor=t["receptor"],
                    motif_name=t["motif_name"] or "",
                    sequence=f"[small-molecule pharmacophore: {pharma['name']}]",
                    linker=(linker or {}).get("name", ""),
                    chelator=(chelator or {}).get("name", ""),
                    isotope=iso or "",
                    isotope_pair=pair or "",
                    smiles=pharma["smiles"],
                    conjugate_smiles=conjugate or pharma["smiles"],
                    scores=scores,
                )
                cand.descriptors = desc
                cand.rationale = {
                    "target": t["why"],
                    "sequence": (
                        f"No curated linear peptide motif exists for {t['receptor']}; "
                        f"the engine therefore used the reference small-molecule "
                        f"pharmacophore '{pharma['name']}' ({pharma.get('category')}) "
                        f"from the small-molecule database."
                    ),
                    "modifications": pharma.get("notes") or "",
                    "linker_pk": _linker_text(req, linker),
                    "chelator_isotope": _chelator_text(req, chelator, iso, pair),
                    "scores": _scores_text(scores),
                }
                candidates.append(cand)

        # ---- rank ------------------------------------------------------
        candidates.sort(key=lambda c: -c.scores.get("composite", 0))
        # deterministic de-duplication by conjugate structure
        seen: set[str] = set()
        unique: list[Candidate] = []
        for c in candidates:
            key = c.conjugate_smiles or c.smiles
            if key in seen:
                continue
            seen.add(key)
            unique.append(c)
        for i, c in enumerate(unique[: req.n_candidates], start=1):
            c.rank = i
        return {
            "request": req,
            "targets": targets,
            "candidates": unique[: req.n_candidates],
            "errors": errors,
            "weights": dict(WEIGHTS),
        }


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------

def _code_of(spec: ResidueSpec) -> str:
    mapping = {"DPhe": "F", "DTyr": "Y", "DTrp": "W", "DLeu": "L", "Nle": "L",
               "Cha": "F", "Nal": "F", "Nal3": "F", "Cpa": "F"}
    return mapping.get(spec.code3, spec.code3)


def _display_sequence(specs: list[ResidueSpec], mods: list[str], ring: str | None) -> str:
    parts = []
    for i, sp in enumerate(specs, start=1):
        name = sp.code3
        if sp.d:
            name = f"D-{name}"
        if sp.n_methyl:
            name = f"NMe-{name}"
        parts.append(name)
    seq = "-".join(parts)
    tags = []
    if ring == "disulfide":
        tags.append("cyclic (S-S)")
    elif ring == "head_to_tail":
        tags.append("cyclic (head-to-tail)")
    if any("amidation" in m for m in mods):
        tags.append("C-NH2")
    if any("acetylation" in m for m in mods):
        tags.append("N-Ac")
    if tags:
        seq += " [" + ", ".join(tags) + "]"
    return seq


def _profile_dict(profile) -> dict:
    return {
        "mw": profile.mw, "exact_mass": profile.exact_mass, "formula": profile.formula,
        "pi": profile.pi, "net_charge_74": profile.net_charge_74,
        "gravy": profile.gravy, "instability_index": profile.instability_index,
        "aromaticity": profile.aromaticity, "aliphatic_index": profile.aliphatic_index,
        "hbd": profile.hbd, "hba": profile.hba, "tpsa": profile.tpsa,
        "logp": profile.logp, "rotatable_bonds": profile.rotatable_bonds,
        "frac_sp3": profile.frac_sp3,
        "aggregation_risk": profile.aggregation_risk,
        "clearance_class": profile.clearance_class,
        "half_life_band": profile.half_life_band,
        "protParam_projection": profile.protparam_projection,
        "warnings": list(profile.warnings),
        "rationale": list(profile.rationale),
    }


def _linker_text(req: DesignRequest, linker: dict | None) -> str:
    if req.construct == "Bare Peptide Only":
        return ("Construct = bare peptide: no linker is attached. "
                "Fast renal clearance is expected (good for diagnostic imaging "
                "contrast, suboptimal for therapy - consider a linker).")
    if not linker:
        return "No suitable linker found in the database."
    long_hl = req.half_life.lower().startswith("long")
    return (
        f"Selected linker '{linker['name']}' (class {linker['linker_class']}, "
        f"PK role {linker['pk_role']}) because the requested profile is "
        f"'{req.half_life}' and this role scores "
        f"{'1.0 for long half-life' if long_hl else '1.0 for rapid clearance'}. "
        f"Spacer: {linker['spacer_length']}. {linker.get('notes', '')}"
    )


def _chelator_text(req: DesignRequest, chelator: dict | None, iso: str | None,
                   pair: str | None) -> str:
    if req.construct == "Bare Peptide Only":
        return "Construct excludes a chelator (bare peptide)."
    if not chelator:
        return "No chelator required/selected."
    txt = (
        f"Chelator '{chelator['name']}' (denticity {chelator['denticity']}) "
        f"was chosen for {iso or 'the requested application'}: compatible "
        f"isotopes {chelator['isotopes']}. Labeling: {chelator['labeling']}. "
        f"Application tag: {chelator['application']}."
    )
    if pair:
        txt += f" Theranostic matched pair: {pair}."
    return txt


def _scores_text(scores: dict[str, float]) -> str:
    lines = [
        f"{k} = {v:.3f} (weight {WEIGHTS[k]:.2f}, contribution {WEIGHTS[k] * v:.3f})"
        for k, v in scores.items() if k in WEIGHTS
    ]
    lines.append(f"COMPOSITE = {scores.get('composite', 0):.4f}  "
                 "(= sum of weight x component)")
    return "\n".join(lines)


def _build_rationale(self, t, req, variant, parsed, cand, linker, chelator,
                     iso, pair, profile) -> dict[str, str]:
    mods = cand.modifications
    target_txt = (
        f"{t['receptor']} ({t['full_name']}, {t['family']}) was prioritised with "
        f"curated specificity {t['specificity']:.2f}. Expression: "
        f"{t['expression_profile']} Suitability tags: {t['suitability']}; "
        f"internalisation: {t['internalization']}. Selection basis: {t['why']}. "
        f"Reference: {t.get('reference_notes') or t.get('receptor_notes') or ''}"
    )
    seq_txt = (
        f"Candidate derived from reference motif '{t['motif_name']}' "
        f"({t['motif_sequence']}) - mechanism {cand.mechanism}. "
        f"Requested mechanism: {req.mechanism.lower()}. "
        + ("Modifications applied: " + "; ".join(mods) if mods else
           "Used the published motif without modification.")
    )
    if mods:
        seq_txt += (
            " Biochemical rationale: terminal D-residues resist aminopeptidase "
            "editing; N-methylation removes the backbone NH H-bond donor at "
            "scissile bonds, blocking endopeptidase cleavage; cyclisation "
            "restricts the bioactive conformation and shields the backbone; "
            "C-terminal amidation prevents carboxypeptidase trimming."
        )
    stab_txt = (
        f"Stability requirement '{req.stability}'. Modification index for this "
        f"candidate reflects the transformations above; composite stability "
        f"component = {cand.scores.get('stability', 0):.3f}."
    )
    length_txt = (
        f"Length {len(cand.codes)} residues"
        + (f" (user-specified {req.length})" if req.length else
           f" (auto-selected from receptor motif optimum {t.get('optimal_length')})")
        + f"; mechanism fit for {req.mechanism.lower()} receptor engagement."
    )
    desc_txt = (
        f"Descriptors (computed): MW {profile.mw}, formula {profile.formula}, "
        f"pI {profile.pi}, net charge(pH7.4) {profile.net_charge_74}, "
        f"GRAVY {profile.gravy}, instability index {profile.instability_index}, "
        f"aromaticity {profile.aromaticity}, cLogP {profile.logp}, "
        f"TPSA {profile.tpsa}, aggregation risk {profile.aggregation_risk}, "
        f"predicted clearance: {profile.clearance_class} "
        f"({profile.half_life_band}). {(' / '.join(profile.rationale))[:600]}"
    )
    return {
        "target": target_txt,
        "sequence": seq_txt,
        "modifications": stab_txt + " " + length_txt,
        "linker_pk": _linker_text(req, linker),
        "chelator_isotope": _chelator_text(req, chelator, iso, pair),
        "descriptors": desc_txt,
        "scores": _scores_text(cand.scores),
    }


DesignEngine._rationale = _build_rationale
