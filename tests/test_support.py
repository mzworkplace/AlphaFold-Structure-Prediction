"""Descriptors, exporters, i18n/theme, AI offline behaviour."""

from __future__ import annotations

from drugdesign import exporters
from drugdesign.ai_client import DEFAULT_SETTINGS, enhance_rationale
from drugdesign.chem import validate_smiles
from drugdesign.descriptors import peptide_profile, rdkit_smiles_descriptors
from drugdesign.i18n import available_languages, is_rtl, set_language, tr
from drugdesign.theme import THEMES, qss_for


def test_aspirin_descriptors():
    d = rdkit_smiles_descriptors("CC(=O)Oc1ccccc1C(=O)O")
    assert 170 < d["mw"] < 190
    assert d["charge"] == 0


def test_peptide_profile():
    p = peptide_profile(["Tyr", "Arg", "Gly", "Asp"],
                        "NCC(=O)NC(=O)C",
                        kd_map={"Tyr": 0.26, "Arg": -2.53, "Gly": -0.74,
                                "Asp": -3.5})
    assert 0 < p.pi < 14
    assert isinstance(p.gravy, float)
    assert isinstance(p.instability_index, float)
    assert p.clearance_class
    assert p.rationale


def test_exporters_all_formats(design_result, tmp_path):
    paths = exporters.export_all(design_result, tmp_path)
    for key in ("csv", "json", "sdf", "html", "pdf"):
        assert key in paths and paths[key].stat().st_size > 100
    html = paths["html"].read_text(encoding="utf-8")
    assert "Target selection rationale" in html
    assert "COMPOSITE" in html
    sdf = paths["sdf"].read_text(encoding="utf-8")
    assert sdf.count("$$$$") == len(design_result["candidates"])


def test_i18n_switch():
    set_language("en")
    en = tr("app.title")
    set_language("fa")
    fa = tr("app.title")
    assert is_rtl()
    assert fa != en and "طراحی" in fa
    assert {c for c, _ in available_languages()} == {"en", "fa"}
    set_language("en")
    assert not is_rtl()


def test_themes_nonempty():
    for mode in THEMES:
        qss = qss_for(mode)
        assert len(qss) > 500
        assert "QMainWindow" in qss or "QWidget" in qss


def test_ai_passthrough_offline():
    local = {"target": "x"}
    assert enhance_rationale(local, {}, {**DEFAULT_SETTINGS,
                                         "enabled": False}) == local
    assert enhance_rationale(local, {}, {**DEFAULT_SETTINGS,
                                         "enabled": True,
                                         "api_key": ""}) == local


def test_conjugate_smiles_valid(design_result):
    for c in design_result["candidates"]:
        ok, msg = validate_smiles(c.conjugate_smiles)
        assert ok, msg
