================================================================================
DrugDesign — Intelligent Peptide & Radiopharmaceutical Design Studio
README  ·  Windows desktop application  ·  version 1.0.0
================================================================================

CONTENTS OF THIS FOLDER
-----------------------
  DrugDesign.exe     Standalone Windows x64 application (one-file build,
                     ~90.9 MB, SHA-256:
                     947d4a6236ce443cec977aa12d67cb398ba6c0d5e1313a2ee88af2fecb8acc5f)
  README.txt         This file.

REQUIREMENTS
------------
  Windows 10/11 x64. No Python, no installation, no drivers required —
  just double-click DrugDesign.exe. First launch may take a few seconds
  while the application unpacks to a temporary folder (normal for
  one-file builds). A writable %APPDATA%\DrugDesign folder is used for
  the local SQLite database, settings and the self-test log.

WHAT IT DOES
------------
  Design targeted peptide radiopharmaceuticals end-to-end:
    1. Pick a cancer and subtype (e.g. Breast Cancer -> Triple-Negative (TNBC)),
       application mode (Diagnostic / Therapeutic / Theranostic), construct
       type (Peptide+Linker+Chelator or bare peptide), mechanism
       (Agonist / Antagonist), metabolic-stability goal, PK half-life goal,
       optional fixed peptide length and the number of candidates N
       (default 10).
    2. The local design engine returns RANKED candidates with:
       - real molecular structures (RDKit): peptide, linker, chelator and
         the assembled conjugate;
       - a five-component composite score (specificity, pharmacophore fit,
         stability, PK alignment, synthesizability) with the full weighted
         breakdown shown per candidate;
       - a per-peptide scientific rationale (target selection, sequence
         origin, modifications and their biochemical justification, linker
         PK role, chelator/radionuclide pairing, computed descriptors);
       - computed descriptors: MW, molecular formula, pI, net charge pH 7.4,
         GRAVY, instability index, aromaticity, cLogP, TPSA, aggregation
         risk, predicted clearance class and half-life band (RDKit +
         Biopython ProtParam);
       - interactive2D (SVG) and3D (ETKDG-embedded, rotatable) views.
    3. Export the study as CSV, JSON, SDF, HTML report or PDF report.

  Databases page: manual CRUD for the five curated databases —
  amino acids (incl. non-standard: D-amino acids, NMe, Aib, 2-Nal, Cha,
  Nle, Sta, Hyp, Cpa, Cit …), cancers/subtypes/receptors/biomarkers with
  reference motifs, linkers (PEG2/4/8, GSG, Pip, Ahx, Aoc, IPBA, tEB,
  cleavable MVK …), chelators (DOTA, NOTA, NODAGA, DOTA-GA, Macropa, PSC,
  HYNIC, DTPA, DFO) and small molecules — with CSV/JSON import/export.

  Settings page: Light/Dark theme, English / فارسی (Persian, full RTL)
  language toggle, and an OPTIONAL AI commentary panel (OpenAI-compatible,
  OpenRouter, Gemini, Anthropic). AI can only add a commentary paragraph
  to the locally computed rationale — it is never required and never
  gates the engine.

ANTI-MOCK POLICY
----------------
  No demo data and no placeholder logic. Every structure is assembled with
  real RDKit reaction templates and stereochemistry checks; every descriptor
  comes from RDKit or Biopython; every score is the printed weighted sum of
  its components; seed entries were validated (CIP labels, molecular
  formulas, motif assembly). Curated seed rows whose structures could not be
  verified from primary/curated chemical sources were omitted rather than
  invented.

VERIFICATION (what was actually run)
------------------------------------
  Source / CI (GitHub Actions, windows-latest, Python 3.11):
    - pytest suite: 30/30 passed (chemistry, database, engine,
      descriptors, exporters, i18n/themes, AI-offline behaviour).
    - Packaged executable self-test (DrugDesign.exe --selftest): 9/9 passed:
        seed database · acceptance query (Breast -> TNBC / Theranostic /
        Peptide+Linker+Chelator / Antagonist / High Stability / Long
        Half-Life -> exactly10 ranked, conjugated candidates with rationale)
        · all curated motif builds · descriptors · exports (CSV/JSON/SDF/
        HTML/PDF) · CRUD roundtrip · i18n en/fa + themes · AI offline
        passthrough · GUI smoke (navigation, theme switch, RTL switch).
    - Size gate: executable must be <=100 MB (this build: ~90.9 MB).
  Full self-test report is written next to the data folder after each run:
    %APPDATA%\DrugDesign\drugdesign_selftest.log

ARCHITECTURE (short)
--------------------
  main.py (entry, --selftest / --db / --lang / --theme flags)
  drugdesign/
    chem.py        sequence parser (tags, D/NMe, cyclo/disulfide), peptide
                   builder, mapped amide-coupling reactions, CIP validation
    seed_data.py   curated §7 seed tables (validated)
    db.py          SQLite schema + seeding + CRUD + engine queries
    descriptors.py GRAVY, charge, ProtParam, aggregation, clearance rules
    engine.py      target selection -> variant generation -> construct
                   assembly -> five-component scoring -> rationale text
    exporters.py   CSV / JSON / SDF / HTML report / PDF report
    ai_client.py   optional OpenAI/Gemini/Anthropic/OpenRouter commentary
    ui/            PySide6 sidebar app: overview, design studio, database
                   CRUD, settings, about;2D SVG +3D pyqtgraph views
    i18n/          en.json, fa.json      theme.py: Light/Dark QSS
    fonts/         Vazirmatn (OFL) for Persian      assets/: 3Dmol.js
  tests/           pytest suite                DrugDesign.spec: slim build
  .github/workflows/windows-build.yml          CI build + self-test + gate

DISCLAIMER
----------
  Research and educational use only. Candidates require experimental
  validation before any translational or clinical consideration.
================================================================================
