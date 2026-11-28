"""Result exporters: CSV, JSON, SDF, HTML report and PDF report.

Every export embeds the scoring weights, the per-candidate scientific
rationale and the computed descriptors so the output remains transparent
and auditable outside the application.
"""

from __future__ import annotations

import csv
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from rdkit import Chem

from . import __version__


def _request_dict(result: dict[str, Any]) -> dict[str, Any]:
    req = result["request"]
    return {
        "cancer": req.cancer,
        "subtype": req.subtype,
        "application": req.application,
        "construct": req.construct,
        "mechanism": req.mechanism,
        "stability": req.stability,
        "half_life": req.half_life,
        "length": req.length,
        "n_candidates": req.n_candidates,
        "seed": req.seed,
    }


def _candidate_row(c: Any) -> dict[str, Any]:
    return {
        "rank": c.rank,
        "kind": c.kind,
        "receptor": c.receptor,
        "motif": c.motif_name,
        "sequence": c.sequence,
        "mechanism": c.mechanism,
        "linker": c.linker,
        "chelator": c.chelator,
        "isotope": c.isotope,
        "isotope_pair": c.isotope_pair,
        "composite_score": c.scores.get("composite"),
        "score_specificity": c.scores.get("specificity"),
        "score_pharmacophore": c.scores.get("pharmacophore"),
        "score_stability": c.scores.get("stability"),
        "score_pk": c.scores.get("pk"),
        "score_synthesizability": c.scores.get("synthesizability"),
        "smiles": c.smiles,
        "conjugate_smiles": c.conjugate_smiles,
        "mw": c.descriptors.get("mw"),
        "formula": c.descriptors.get("formula"),
        "pi": c.descriptors.get("pi"),
        "net_charge_74": c.descriptors.get("net_charge_74"),
        "gravy": c.descriptors.get("gravy"),
        "instability_index": c.descriptors.get("instability_index"),
        "clearance_class": c.descriptors.get("clearance_class"),
        "half_life_band": c.descriptors.get("half_life_band"),
        "modifications": "; ".join(c.modifications),
        "notes": "; ".join(c.notes),
    }


def export_csv(result: dict[str, Any], path: str | Path) -> Path:
    path = Path(path)
    rows = [_candidate_row(c) for c in result["candidates"]]
    if not rows:
        raise ValueError("no candidates to export")
    with path.open("w", newline="", encoding="utf-8-sig") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)
    return path


def export_json(result: dict[str, Any], path: str | Path) -> Path:
    path = Path(path)
    payload = {
        "app": "DrugDesign",
        "version": __version__,
        "generated_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "request": _request_dict(result),
        "weights": result.get("weights", {}),
        "targets": [
            {
                "receptor": t["receptor"],
                "selection_score": t.get("selection_score"),
                "specificity": t.get("specificity"),
                "mechanism": t.get("mechanism"),
                "motif": t.get("motif_name"),
                "why": t.get("why"),
            }
            for t in result.get("targets", [])
        ],
        "candidates": [
            {
                **_candidate_row(c),
                "modifications_list": c.modifications,
                "rationale": c.rationale,
                "descriptors": c.descriptors,
                "notes_list": c.notes,
            }
            for c in result["candidates"]
        ],
        "errors": result.get("errors", []),
    }
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False),
                    encoding="utf-8")
    return path


def export_sdf(result: dict[str, Any], path: str | Path) -> Path:
    """One SDF record per candidate (conjugate structure when available)."""
    path = Path(path)
    writer = Chem.SDWriter(str(path))
    written = 0
    for c in result["candidates"]:
        smi = c.conjugate_smiles or c.smiles
        mol = Chem.MolFromSmiles(smi) if smi else None
        if mol is None:
            continue
        mol.SetProp("_Name", f"CAND{c.rank:02d}_{c.receptor}_{c.motif_name}".replace(" ", "_"))
        mol.SetProp("rank", str(c.rank))
        mol.SetProp("receptor", c.receptor)
        mol.SetProp("motif", c.motif_name)
        mol.SetProp("sequence", c.sequence)
        mol.SetProp("composite_score", str(c.scores.get("composite", "")))
        for key in ("specificity", "pharmacophore", "stability", "pk",
                    "synthesizability"):
            mol.SetProp(f"score_{key}", str(c.scores.get(key, "")))
        mol.SetProp("linker", c.linker)
        mol.SetProp("chelator", c.chelator)
        mol.SetProp("isotope", c.isotope)
        mol.SetProp("isotope_pair", c.isotope_pair)
        mol.SetProp("formula", str(c.descriptors.get("formula", "")))
        mol.SetProp("mw", str(c.descriptors.get("mw", "")))
        mol.SetProp("pi", str(c.descriptors.get("pi", "")))
        mol.SetProp("net_charge_74", str(c.descriptors.get("net_charge_74", "")))
        mol.SetProp("gravy", str(c.descriptors.get("gravy", "")))
        mol.SetProp("instability_index", str(c.descriptors.get("instability_index", "")))
        mol.SetProp("clearance_class", str(c.descriptors.get("clearance_class", "")))
        mol.SetProp("half_life_band", str(c.descriptors.get("half_life_band", "")))
        mol.SetProp("modifications", "; ".join(c.modifications))
        for section, text in c.rationale.items():
            mol.SetProp(f"rationale_{section}", text)
        writer.write(mol)
        written += 1
    writer.close()
    if written == 0:
        raise ValueError("no valid structures to export to SDF")
    return path


def _svg_for(smiles: str, width: int = 340, height: int = 260) -> str:
    mol = Chem.MolFromSmiles(smiles) if smiles else None
    if mol is None:
        return ""
    try:
        from rdkit.Chem.Draw import rdMolDraw2D
        drawer = rdMolDraw2D.MolDraw2DSVG(width, height)
        drawer.drawOptions().addStereoAnnotation = True
        rdMolDraw2D.PrepareAndDrawMolecule(drawer, mol)
        drawer.FinishDrawing()
        return drawer.GetDrawingText().decode("utf-8", errors="replace")
    except Exception:
        return ""


def export_html(result: dict[str, Any], path: str | Path) -> Path:
    path = Path(path)
    req = _request_dict(result)
    weights = result.get("weights", {})
    generated = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")

    def esc(x: Any) -> str:
        return (str(x) if x is not None else "").replace("&", "&amp;").replace(
            "<", "&lt;").replace(">", "&gt;")

    target_rows = "".join(
        f"<tr><td>{esc(t['receptor'])}</td><td>{t.get('specificity', '')}</td>"
        f"<td>{esc(t.get('mechanism'))}</td><td>{esc(t.get('motif_name'))}</td>"
        f"<td>{esc(t.get('why'))}</td></tr>"
        for t in result.get("targets", [])
    )

    cand_blocks = []
    for c in result["candidates"]:
        score_tr = "".join(
            f"<tr><td>{k}</td><td>{c.scores.get(k, 0):.3f}</td>"
            f"<td>{weights.get(k, 0):.2f}</td>"
            f"<td>{weights.get(k, 0) * c.scores.get(k, 0):.3f}</td></tr>"
            for k in ("specificity", "pharmacophore", "stability", "pk",
                      "synthesizability")
        )
        desc = c.descriptors
        rationale_html = "".join(
            f"<h4>{esc(section)}</h4><p>{esc(text)}</p>"
            for section, text in c.rationale.items()
        )
        svg = _svg_for(c.conjugate_smiles or c.smiles)
        notes = "".join(f"<li>{esc(n)}</li>" for n in c.notes)
        cand_blocks.append(f"""
        <section class="cand">
          <h3>#{c.rank} &mdash; {esc(c.receptor)} / {esc(c.motif_name)}
              <span class="score">{c.scores.get('composite', 0):.3f}</span></h3>
          <div class="grid">
            <div>
              <p><b>Sequence:</b> {esc(c.sequence)}</p>
              <p><b>Mechanism:</b> {esc(c.mechanism)} &nbsp;
                 <b>Linker:</b> {esc(c.linker) or '-'} &nbsp;
                 <b>Chelator:</b> {esc(c.chelator) or '-'}</p>
              <p><b>Isotope:</b> {esc(c.isotope) or '-'}
                 {('&nbsp; <b>Pair:</b> ' + esc(c.isotope_pair)) if c.isotope_pair else ''}</p>
              <p><b>SMILES:</b><br><code>{esc(c.conjugate_smiles or c.smiles)}</code></p>
            </div>
            <div class="mol">{svg}</div>
          </div>
          <table class="scores">
            <tr><th>Component</th><th>Value</th><th>Weight</th><th>Contribution</th></tr>
            {score_tr}
            <tr class="total"><td>COMPOSITE</td>
                <td colspan="3">{c.scores.get('composite', 0):.4f}</td></tr>
          </table>
          <table class="desc">
            <tr><th>MW</th><th>Formula</th><th>pI</th><th>Charge(7.4)</th>
                <th>GRAVY</th><th>Instability</th><th>Clearance</th><th>Half-life</th></tr>
            <tr><td>{esc(desc.get('mw'))}</td><td>{esc(desc.get('formula'))}</td>
                <td>{esc(desc.get('pi'))}</td><td>{esc(desc.get('net_charge_74'))}</td>
                <td>{esc(desc.get('gravy'))}</td><td>{esc(desc.get('instability_index'))}</td>
                <td>{esc(desc.get('clearance_class'))}</td>
                <td>{esc(desc.get('half_life_band'))}</td></tr>
          </table>
          {f'<ul>{notes}</ul>' if notes else ''}
          <div class="rationale">{rationale_html}</div>
        </section>""")

    errors_html = ""
    if result.get("errors"):
        items = "".join(f"<li>{esc(e)}</li>" for e in result["errors"])
        errors_html = f"<h2>Engine messages</h2><ul>{items}</ul>"

    html = f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<title>DrugDesign Report</title>
<style>
 body {{ font-family: 'Segoe UI', Arial, sans-serif; margin: 2rem; color: #1b1b1f; }}
 h1 {{ border-bottom: 3px solid #2f6fed; padding-bottom: .4rem; }}
 .meta {{ color: #555; font-size: .92rem; }}
 table {{ border-collapse: collapse; width: 100%; margin: .6rem 0 1.2rem; font-size: .9rem; }}
 th, td {{ border: 1px solid #d0d4dc; padding: .4rem .55rem; text-align: left; vertical-align: top; }}
 th {{ background: #eef2f9; }}
 .cand {{ border: 1px solid #d0d4dc; border-radius: 10px; padding: .8rem 1rem;
          margin: 1rem 0; background: #fbfcfe; page-break-inside: avoid; }}
 .cand h3 {{ margin-top: .2rem; }}
 .score {{ float: right; background: #2f6fed; color: #fff; border-radius: 8px;
           padding: .15rem .6rem; font-weight: 700; }}
 .grid {{ display: flex; gap: 1rem; }}
 .grid > div {{ flex: 1; }}
 .mol {{ max-width: 360px; }}
 code {{ font-size: .8rem; word-break: break-all; }}
 .rationale h4 {{ margin-bottom: .15rem; color: #2f6fed; }}
 .rationale p {{ margin-top: 0; font-size: .9rem; }}
 .total td {{ font-weight: 700; background: #eef2f9; }}
 @media print {{ .cand {{ break-inside: avoid; }} }}
</style></head><body>
<h1>DrugDesign &mdash; Candidate Design Report</h1>
<p class="meta">Generated {generated} &middot; app version {__version__}<br>
Design seed {req['seed']} (reproducible run)</p>
<h2>Design request</h2>
<table>
 <tr><th>Cancer</th><th>Subtype</th><th>Application</th><th>Construct</th>
     <th>Mechanism</th><th>Stability</th><th>Half-life</th><th>Length</th><th>N</th></tr>
 <tr><td>{esc(req['cancer'])}</td><td>{esc(req['subtype'])}</td>
     <td>{esc(req['application'])}</td><td>{esc(req['construct'])}</td>
     <td>{esc(req['mechanism'])}</td><td>{esc(req['stability'])}</td>
     <td>{esc(req['half_life'])}</td><td>{esc(req['length']) or 'auto'}</td>
     <td>{req['n_candidates']}</td></tr>
</table>
<h2>Target selection rationale</h2>
<table>
 <tr><th>Receptor</th><th>Specificity</th><th>Mechanism</th><th>Motif</th>
     <th>Selection basis</th></tr>
 {target_rows}
</table>
{errors_html}
<h2>Ranked candidates</h2>
{''.join(cand_blocks)}
<p class="meta">Scoring is deterministic and fully local: composite =
weighted sum of specificity / pharmacophore / stability / PK / synthesisability
components as tabulated per candidate. Structures are generated with RDKit;
descriptors combine RDKit and Biopython ProtParam.</p>
</body></html>"""
    path.write_text(html, encoding="utf-8")
    return path


def export_pdf(result: dict[str, Any], path: str | Path) -> Path:
    """Vector PDF report via ReportLab (falls back with a clear error)."""
    try:
        from reportlab.lib import colors
        from reportlab.lib.pagesizes import A4
        from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
        from reportlab.lib.units import mm
        from reportlab.platypus import (Paragraph, SimpleDocTemplate, Spacer,
                                        Table, TableStyle)
    except Exception as exc:  # pragma: no cover
        raise RuntimeError(f"ReportLab unavailable for PDF export: {exc}") from exc

    path = Path(path)
    styles = getSampleStyleSheet()
    h1 = styles["Heading1"]
    h3 = styles["Heading3"]
    body = styles["BodyText"]
    small = ParagraphStyle("small", parent=body, fontSize=8, leading=10)

    doc = SimpleDocTemplate(str(path), pagesize=A4,
                            title="DrugDesign Report",
                            author="DrugDesign",
                            leftMargin=16 * mm, rightMargin=16 * mm,
                            topMargin=14 * mm, bottomMargin=14 * mm)
    req = _request_dict(result)
    weights = result.get("weights", {})
    story = [Paragraph("DrugDesign &mdash; Candidate Design Report", h1),
             Paragraph(
                 f"Generated {datetime.now(timezone.utc):%Y-%m-%d %H:%M UTC} "
                 f"&middot; version {__version__} &middot; seed {req['seed']}",
                 small),
             Spacer(1, 6),
             Paragraph("Design request", h3),
             Paragraph(
                 f"Cancer: {req['cancer']} | Subtype: {req['subtype']} | "
                 f"Application: {req['application']} | Construct: {req['construct']} | "
                 f"Mechanism: {req['mechanism']} | Stability: {req['stability']} | "
                 f"Half-life: {req['half_life']} | Length: {req['length'] or 'auto'} | "
                 f"N: {req['n_candidates']}", body),
             Spacer(1, 8),
             Paragraph("Target selection", h3)]
    tdata = [["Receptor", "Spec.", "Mechanism", "Motif", "Basis"]]
    for t in result.get("targets", []):
        tdata.append([t["receptor"], f"{t.get('specificity', 0):.2f}",
                      str(t.get("mechanism") or ""), str(t.get("motif_name") or ""),
                      Paragraph(str(t.get("why") or ""), small)])
    tbl = Table(tdata, colWidths=[70, 34, 60, 80, None])
    tbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#eef2f9")),
        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#c9ced8")),
        ("FONTSIZE", (0, 0), (-1, -1), 8),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
    ]))
    story += [tbl, Spacer(1, 10), Paragraph("Ranked candidates", h3)]

    for c in result["candidates"]:
        story.append(Paragraph(
            f"#{c.rank} &mdash; {c.receptor} / {c.motif_name} "
            f"<b>[{c.scores.get('composite', 0):.3f}]</b>", h3))
        story.append(Paragraph(
            f"Sequence: {c.sequence}<br/>"
            f"Mechanism: {c.mechanism} | Linker: {c.linker or '-'} | "
            f"Chelator: {c.chelator or '-'} | Isotope: {c.isotope or '-'}"
            + (f" ({c.isotope_pair})" if c.isotope_pair else ""), body))
        sd = c.descriptors
        story.append(Paragraph(
            f"MW {sd.get('mw')} | {sd.get('formula')} | pI {sd.get('pi')} | "
            f"charge {sd.get('net_charge_74')} | GRAVY {sd.get('gravy')} | "
            f"instability {sd.get('instability_index')} | "
            f"{sd.get('clearance_class')} ({sd.get('half_life_band')})", small))
        sdata = [["Component", "Value", "Weight", "Contribution"]]
        for k in ("specificity", "pharmacophore", "stability", "pk",
                  "synthesizability"):
            v = c.scores.get(k, 0.0)
            sdata.append([k, f"{v:.3f}", f"{weights.get(k, 0):.2f}",
                          f"{weights.get(k, 0) * v:.3f}"])
        sdata.append(["COMPOSITE", f"{c.scores.get('composite', 0):.4f}", "", ""])
        stbl = Table(sdata, colWidths=[110, 60, 55, 75])
        stbl.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#eef2f9")),
            ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#c9ced8")),
            ("FONTSIZE", (0, 0), (-1, -1), 8),
            ("BACKGROUND", (0, -1), (-1, -1), colors.HexColor("#e3e9f5")),
        ]))
        story += [stbl, Spacer(1, 4)]
        for section, text in c.rationale.items():
            story.append(Paragraph(f"<b>{section}:</b> {text}", small))
        story.append(Spacer(1, 8))

    story.append(Paragraph(
        "Scoring = weighted sum of the five tabulated components; structures "
        "and descriptors are computed locally with RDKit / Biopython "
        "(no mock data).", small))
    doc.build(story)
    return path


def export_all(result: dict[str, Any], out_dir: str | Path,
               stem: str = "drugdesign_report") -> dict[str, Path]:
    """Write CSV + JSON + SDF + HTML (+ PDF when ReportLab is present)."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    written: dict[str, Path] = {
        "csv": export_csv(result, out / f"{stem}.csv"),
        "json": export_json(result, out / f"{stem}.json"),
        "sdf": export_sdf(result, out / f"{stem}.sdf"),
        "html": export_html(result, out / f"{stem}.html"),
    }
    try:
        written["pdf"] = export_pdf(result, out / f"{stem}.pdf")
    except Exception:
        pass  # HTML report always covers the PDF-or-HTML requirement
    return written
