"""DrugDesign self-test.

Run:  python -m drugdesign.selftest          (logic + optional GUI smoke)
      DrugDesign.exe --selftest              (same, from the packaged app)

Exit code 0 = all checks passed. Every check prints a PASS/FAIL line so the
run doubles as a verification report for CI.
"""

from __future__ import annotations

import os
import sys
import tempfile
import traceback
from pathlib import Path

PASS = 0
FAIL = 0
LOG_LINES: list[str] = []


def _attach_console() -> None:
    """Windowed (console=False) frozen builds: re-attach the parent console
    when running under a terminal (CI) so PASS/FAIL lines are visible."""
    if os.name != "nt":
        return
    try:
        import ctypes
        k32 = ctypes.windll.kernel32
        if not k32.AttachConsole(-1):
            return
        import io
        sys.stdout = io.TextIOWrapper(open(1, "wb", closefd=False),
                                      encoding="utf-8", errors="replace")
        sys.stderr = io.TextIOWrapper(open(2, "wb", closefd=False),
                                      encoding="utf-8", errors="replace")
    except Exception:
        pass


def _emit(line: str) -> None:
    LOG_LINES.append(line)
    try:
        print(line, flush=True)
    except Exception:
        pass


def _write_log() -> None:
    """Persist the report so packaged (windowed) builds can show results."""
    try:
        from .resources import user_data_dir
        path = Path(user_data_dir()) / "drugdesign_selftest.log"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("\n".join(LOG_LINES) + "\n", encoding="utf-8")
    except Exception:
        pass


def check(name: str, fn) -> None:
    global PASS, FAIL
    try:
        fn()
        PASS += 1
        _emit(f"PASS  {name}")
    except Exception as exc:
        FAIL += 1
        _emit(f"FAIL  {name}: {exc}")
        try:
            traceback.print_exc(limit=3)
        except Exception:
            pass
    _write_log()


def _t(label: str, cond: bool, detail: str = "") -> None:
    if not cond:
        raise AssertionError(f"{label} {detail}".strip())


# ---------------------------------------------------------------------------
# logic checks
# ---------------------------------------------------------------------------

def check_seed() -> Path:
    from drugdesign.db import Database

    tmp = tempfile.mkdtemp(prefix="dd_selftest_")
    db_path = Path(tmp) / "selftest.db"
    db = Database(str(db_path))
    counts = {t: db.count(t) for t in (
        "amino_acids", "receptors", "cancers", "cancer_subtypes",
        "subtype_targets", "linkers", "chelators", "small_molecules")}
    for table, n in counts.items():
        _t(f"seed {table}", n > 0, f"(count={n})")
    db.close()
    return db_path


def check_motif_builds() -> None:
    from drugdesign.chem import build_peptide, parse_sequence
    from drugdesign.db import Database

    db = Database(str(Path(tempfile.gettempdir()) / "dd_selftest.db"))
    known = set(db.amino_acid_map())
    rows = db.conn.execute(
        "SELECT motif_name, motif_sequence FROM subtype_targets "
        "WHERE motif_sequence IS NOT NULL AND motif_sequence != ''").fetchall()
    _t("motifs present", len(rows) >= 15, f"(n={len(rows)})")
    built = 0
    for r in rows:
        parsed = parse_sequence(r["motif_sequence"], known)
        mol = build_peptide(list(parsed.residues), db.amino_acid_map(),
                            cterm_amide=parsed.cterm_amide,
                            nterm_acetyl=parsed.nterm_acetyl,
                            ring_mode=parsed.ring_mode,
                            ring_span=parsed.ring_span)
        _t(f"motif {r['motif_name']}", mol is not None and mol.GetNumAtoms() > 10)
        built += 1
    _t("all motifs built", built == len(rows))
    db.close()


def check_design_query() -> dict:
    """The acceptance query: Breast -> TNBC / Theranostic / Peptide+Linker+
    Chelator / Antagonist / High Stability / Long Half-Life -> 10 candidates."""
    from drugdesign.db import Database
    from drugdesign.engine import DesignEngine, DesignRequest

    db = Database(str(Path(tempfile.gettempdir()) / "dd_selftest.db"))
    eng = DesignEngine(db)
    req = DesignRequest(
        cancer="Breast Cancer", subtype="Triple-Negative (TNBC)",
        application="Theranostic", construct="Peptide + Linker + Chelator",
        mechanism="Antagonist", stability="High Metabolic Stability",
        half_life="Long Half-Life", length=None, n_candidates=10,
    )
    res = eng.design(req)
    cands = res["candidates"]
    _t("candidate count", len(cands) == 10, f"(got {len(cands)})")
    _t("no engine errors", not res["errors"], str(res["errors"][:3]))
    _t("targets selected", len(res["targets"]) >= 4)
    for c in cands:
        sc = c.scores
        for k in ("specificity", "pharmacophore", "stability", "pk",
                  "synthesizability", "composite"):
            _t(f"score {k}", k in sc and 0.0 <= sc[k] <= 1.0001,
               f"(value={sc.get(k)})")
        _t("composite consistent",
           abs(sc["composite"] - sum(
               res["weights"][k] * sc[k] for k in res["weights"])) < 5e-3,
           "rounded components vs rounded composite")
        _t("rationale sections", len(c.rationale) >= 6, str(list(c.rationale)))
        _t("sequence shown", bool(c.sequence))
        _t("descriptors", c.descriptors.get("mw", 0) > 0
           and bool(c.descriptors.get("formula")))
        _t("structure smiles", bool(c.smiles) and bool(c.conjugate_smiles))
        if req.construct != "Bare Peptide Only":
            _t("conjugated", c.conjugate_smiles != c.smiles)
            _t("linker chosen", bool(c.linker))
            _t("chelator chosen", bool(c.chelator))
            _t("isotope chosen", bool(c.isotope))
    ranks = [c.rank for c in cands]
    _t("ranks1..n", ranks == list(range(1, len(cands) + 1)), str(ranks))
    scores = [c.scores["composite"] for c in cands]
    _t("sorted descending", scores == sorted(scores, reverse=True), str(scores))
    db.close()
    return res


def check_descriptors() -> None:
    from drugdesign.descriptors import peptide_profile, rdkit_smiles_descriptors

    prof = peptide_profile(["Tyr", "Arg", "Gly"], "NCC(=O)NC(=O)C",
                           kd_map={"Tyr": 0.26, "Arg": -2.53, "Gly": -0.74})
    _t("pI", 0 < prof.pi < 15, str(prof.pi))
    _t("gravy", isinstance(prof.gravy, float))
    _t("instability", isinstance(prof.instability_index, float))
    d = rdkit_smiles_descriptors("CC(=O)Oc1ccccc1C(=O)O")  # aspirin
    _t("aspirin MW", 170 < d["mw"] < 190, str(d["mw"]))


def check_exports(res: dict) -> None:
    from drugdesign import exporters

    out = Path(tempfile.mkdtemp(prefix="dd_exports_"))
    paths = exporters.export_all(res, out)
    for key in ("csv", "json", "sdf", "html"):
        _t(f"export {key}", key in paths and paths[key].exists()
           and paths[key].stat().st_size > 100)
    html = paths["html"].read_text(encoding="utf-8")
    _t("html rationale", "rationale" in html and "COMPOSITE" in html)
    _t("sdf records", paths["sdf"].read_text(encoding="utf-8").count("$$$$")
       == len(res["candidates"]))


def check_crud() -> None:
    from drugdesign.db import Database

    db = Database(str(Path(tempfile.gettempdir()) / "dd_selftest.db"))
    row = {
        "name": "SELFTEST-MOL", "smiles": "CC(=O)Oc1ccccc1C(=O)O",
        "category": "assay control", "target": "selftest", "notes": "crud",
    }
    rid = db.insert("small_molecules", row)
    _t("insert", isinstance(rid, int) and rid > 0)
    hits = db.list_rows("small_molecules", search="SELFTEST-MOL")
    _t("insert visible", len(hits) == 1 and hits[0]["notes"] == "crud")
    db.update("small_molecules", rid, {"notes": "updated"})
    hits = db.list_rows("small_molecules", search="SELFTEST-MOL")
    _t("update", hits and hits[0]["notes"] == "updated")
    db.delete("small_molecules", rid)
    hits = db.list_rows("small_molecules", search="SELFTEST-MOL")
    _t("delete", not hits)
    db.close()


def check_i18n_theme() -> None:
    from drugdesign.i18n import is_rtl, set_language, tr, available_languages
    from drugdesign.theme import qss_for, THEMES

    set_language("en")
    en_app = tr("app.title")
    if not en_app or en_app == "app.title":
        import sys as _sys
        from pathlib import Path as _P
        from drugdesign.resources import asset_path, bundle_dir, is_frozen
        probe = asset_path("i18n", "en.json")
        roots = []
        meipass = getattr(_sys, "_MEIPASS", None)
        if meipass:
            roots.append(_P(meipass))
        roots.append(_P(bundle_dir()))
        found = []
        for r in roots:
            try:
                found += [str(x) for x in r.rglob("en.json")][:5]
            except Exception:
                pass
        raise AssertionError(
            f"en.json not loaded; probe={probe} exists={probe.exists()} "
            f"frozen={is_frozen()} bundle={bundle_dir()} "
            f"meipass={meipass} found={found}")
    _t("en keys", bool(en_app) and en_app != "app.title")
    set_language("fa")
    _t("rtl on", is_rtl())
    fa_app = tr("app.title")
    _t("fa differs", fa_app != en_app, f"{fa_app} vs {en_app}")
    set_language("en")
    _t("ltr off", not is_rtl())
    _t("languages", {code for code, _ in available_languages()} == {"en", "fa"})
    for mode in THEMES:
        _t(f"qss {mode}", len(qss_for(mode)) > 500)


def check_ai_offline() -> None:
    from drugdesign.ai_client import enhance_rationale, DEFAULT_SETTINGS

    local = {"target": "local rationale", "scores": "1.0"}
    out = enhance_rationale(local, {"x": 1},
                            {**DEFAULT_SETTINGS, "enabled": False})
    _t("ai disabled passthrough", out == local)
    out2 = enhance_rationale(local, {"x": 1},
                             {**DEFAULT_SETTINGS, "enabled": True,
                              "api_key": ""})
    _t("ai no-key passthrough", out2 == local)


# ---------------------------------------------------------------------------
# GUI smoke (offscreen)
# ---------------------------------------------------------------------------

def check_gui() -> None:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    from drugdesign.i18n import set_language, tr
    from drugdesign.resources import register_fonts
    from drugdesign.theme import THEMES, apply_theme  # noqa: F401
    from drugdesign.ui.main_window import MainWindow

    app = QApplication.instance() or QApplication([])
    register_fonts()
    win = MainWindow(db_path=str(Path(tempfile.gettempdir()) / "dd_selftest.db"))
    win.show()
    app.processEvents()
    _t("window title", bool(win.windowTitle()))
    # navigate every page
    for i in range(win.page_count()):
        win.navigate(i)
        app.processEvents()
    # theme switch
    for mode in THEMES:
        apply_theme(app, mode)
        app.processEvents()
    # language switch (RTL)
    set_language("fa")
    win.retranslate()
    app.processEvents()
    set_language("en")
    win.retranslate()
    app.processEvents()
    # run the acceptance design query through the UI controller
    res = win.run_acceptance_design()
    _t("ui design candidates", len(res["candidates"]) == 10)
    win.close()
    app.processEvents()


# ---------------------------------------------------------------------------

def main() -> int:
    _attach_console()
    _emit("=" * 64)
    _emit("DrugDesign self-test")
    _emit("=" * 64)
    check("seed database", check_seed)
    res_holder: dict = {}

    def _design():
        res_holder["res"] = check_design_query()
    check("acceptance design query (Breast->TNBC,10 candidates)", _design)
    check("motif builds (all curated sequences)", check_motif_builds)
    check("descriptor computations", check_descriptors)
    if res_holder.get("res"):
        check("exports (CSV/JSON/SDF/HTML/PDF)",
              lambda: check_exports(res_holder["res"]))
    check("database CRUD roundtrip", check_crud)
    check("i18n en/fa + themes", check_i18n_theme)
    check("AI settings offline passthrough", check_ai_offline)
    check("GUI smoke (offscreen)", check_gui)

    _emit("-" * 64)
    _emit(f"RESULT: {PASS} passed, {FAIL} failed")
    _write_log()
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
