"""Engine: acceptance query, scoring integrity, rationale completeness."""

from __future__ import annotations

from drugdesign.engine import DesignEngine, DesignRequest, WEIGHTS


def test_acceptance_query_ten_candidates(design_result):
    res = design_result
    assert not res["errors"], res["errors"]
    assert len(res["candidates"]) == 10
    ranks = [c.rank for c in res["candidates"]]
    assert ranks == list(range(1, 11))


def test_scores_bounded_and_sorted(design_result):
    res = design_result
    composites = []
    for c in res["candidates"]:
        for k in ("specificity", "pharmacophore", "stability", "pk",
                  "synthesizability", "composite"):
            v = c.scores[k]
            assert 0.0 <= v <= 1.0001, (k, v)
        recomputed = sum(WEIGHTS[k] * c.scores[k] for k in WEIGHTS)
        assert abs(recomputed - c.scores["composite"]) < 5e-3
        composites.append(c.scores["composite"])
    assert composites == sorted(composites, reverse=True)


def test_candidates_are_real_conjugates(design_result):
    res = design_result
    for c in res["candidates"]:
        assert c.linker and c.chelator and c.isotope
        assert c.conjugate_smiles != c.smiles, "conjugation expected"
        from drugdesign.chem import validate_smiles
        ok, msg = validate_smiles(c.conjugate_smiles)
        assert ok, msg


def test_rationale_and_descriptors(design_result):
    res = design_result
    for c in res["candidates"]:
        assert len(c.rationale) >= 6
        assert c.rationale["scores"]
        assert "COMPOSITE" in c.rationale["scores"]
        d = c.descriptors
        assert d["mw"] > 0 and d["formula"]
        assert isinstance(d["gravy"], float)
        assert isinstance(d["instability_index"], float)


def test_target_selection_rationale(design_result):
    res = design_result
    assert res["targets"][0]["receptor"] in {"CXCR4", "GRPR", "uPAR"}
    for t in res["targets"]:
        assert t["why"] and "specificity" in t["why"]


def test_bare_peptide_mode(db):
    eng = DesignEngine(db)
    req = DesignRequest(cancer="Breast Cancer",
                        subtype="Triple-Negative (TNBC)",
                        construct="Bare Peptide Only",
                        application="Diagnostic",
                        n_candidates=5)
    res = eng.design(req)
    assert res["candidates"]
    for c in res["candidates"]:
        assert c.linker == "" and c.chelator == ""
        assert c.conjugate_smiles == c.smiles


def test_short_half_life_prefers_renal_linker(db):
    eng = DesignEngine(db)
    req = DesignRequest(cancer="Breast Cancer",
                        subtype="Triple-Negative (TNBC)",
                        application="Diagnostic",
                        half_life="Short Half-Life",
                        stability="Standard Stability",
                        n_candidates=5)
    res = eng.design(req)
    assert res["candidates"]
    roles = set()
    for c in res["candidates"]:
        row = db.list_rows("linkers", search=c.linker)
        if row:
            roles.add(row[0].get("pk_role"))
    assert roles & {"renal_clearance", "tbr_booster", "hydrophilic_shield"}


def test_deterministic_with_seed(db):
    eng = DesignEngine(db)
    req = DesignRequest(cancer="Prostate Cancer", subtype="mCRPC (metastatic castration-resistant)",
                        application="Theranostic", n_candidates=5,
                        seed=12345)
    a = eng.design(req)
    b = eng.design(req)
    assert [c.smiles for c in a["candidates"]] == \
           [c.smiles for c in b["candidates"]]
