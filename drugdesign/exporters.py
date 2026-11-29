"""Auditable research exports. No synthetic ranking or reproducibility claims."""
from __future__ import annotations
import csv,json
from dataclasses import asdict
from datetime import datetime,timezone
from html import escape
from pathlib import Path
from rdkit import Chem
from . import __version__

def _payload(result):
    return dict(app='DrugDesign',version=__version__,generated_utc=datetime.now(timezone.utc).isoformat(),
        warning='AI research hypotheses. References, pharmacology and structure identity require independent review. No efficacy/affinity scores computed.',
        request=asdict(result['request']),candidates=[asdict(c) for c in result['candidates']],errors=result.get('errors',[]))

def export_json(result,path):
    path=Path(path);path.write_text(json.dumps(_payload(result),ensure_ascii=False,indent=2),'utf-8');return path

def export_csv(result,path):
    path=Path(path)
    rows=[]
    for c in result['candidates']:
        r=asdict(c);r.pop('scores',None)
        r={k:json.dumps(v,ensure_ascii=False) if isinstance(v,(dict,list)) else v for k,v in r.items()}
        # Protect spreadsheet readers against formula injection from provider text.
        r={k:("'"+v if isinstance(v,str) and v.startswith(('=','+','-','@')) else v) for k,v in r.items()}
        rows.append(r)
    if not rows:raise ValueError('No candidates to export.')
    with path.open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.DictWriter(f,fieldnames=list(rows[0]));w.writeheader();w.writerows(rows)
    return path

def export_sdf(result,path):
    path=Path(path);writer=Chem.SDWriter(str(path));count=0
    try:
        for c in result['candidates']:
            mol=Chem.MolFromSmiles(c.smiles) if c.smiles else None
            if mol is None:continue
            for k,v in asdict(c).items():
                mol.SetProp(k,json.dumps(v,ensure_ascii=False) if isinstance(v,(dict,list)) else str(v))
            mol.SetProp('verification','RDKit valence check only; not experimental validation')
            writer.write(mol);count+=1
    finally:writer.close()
    if not count:raise ValueError('No valid structures available for SDF.')
    return path

def export_html(result,path):
    payload=_payload(result)
    blocks=[]
    for c in result['candidates']:
        blocks.append('<section><h2>'+escape(f'Proposal #{c.rank} / {c.receptor}')+'</h2><pre>'+escape(json.dumps(asdict(c),ensure_ascii=False,indent=2))+'</pre></section>')
    html='<!doctype html><html><head><meta charset="utf-8"><title>DrugDesign v2 Research Report</title><style>body{font:15px Segoe UI,sans-serif;margin:40px;color:#173042}section{border:1px solid #b7d8df;padding:20px;margin:24px 0;border-radius:12px}pre{white-space:pre-wrap;overflow-wrap:anywhere}h1{color:#087f8c}</style></head><body><h1>DrugDesign / Research Report</h1><p>'+escape(payload['warning'])+'</p><h2>Design request</h2><pre>'+escape(json.dumps(payload['request'],ensure_ascii=False,indent=2))+'</pre>'+''.join(blocks)+'<h2>Verification messages</h2><pre>'+escape(json.dumps(payload['errors'],ensure_ascii=False,indent=2))+'</pre></body></html>'
    path=Path(path);path.write_text(html,'utf-8');return path

def export_pdf(result,path):
    from reportlab.platypus import SimpleDocTemplate,Paragraph,Spacer
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from .resources import font_files
    styles=getSampleStyleSheet()
    fonts=font_files()
    if fonts:
        pdfmetrics.registerFont(TTFont('DrugDesign',str(fonts[0])))
        for style in styles.byName.values():style.fontName='DrugDesign'
    story=[Paragraph('DrugDesign / Research Report',styles['Title']),Spacer(1,14)]
    payload=_payload(result)
    story.append(Paragraph(escape(payload['warning']),styles['Normal']))
    for c in result['candidates']:
        story.append(Spacer(1,18));story.append(Paragraph(escape(f'Proposal #{c.rank} / {c.receptor}'),styles['Heading2']))
        for k,v in asdict(c).items():
            if k=='scores':continue
            text=json.dumps(v,ensure_ascii=False) if isinstance(v,(dict,list)) else str(v)
            # Paragraphs have bounded lengths and safely escape model-supplied markup.
            for offset in range(0,len(text),1500):
                story.append(Paragraph('<b>'+escape(k)+'</b>: '+escape(text[offset:offset+1500]),styles['Normal']));story.append(Spacer(1,5))
    path=Path(path);SimpleDocTemplate(str(path),pagesize=A4).build(story);return path

def export_all(result,directory):
    directory=Path(directory);directory.mkdir(parents=True,exist_ok=True)
    return {fmt:globals()['export_'+fmt](result,directory/('DrugDesign_report.'+fmt)) for fmt in ('csv','json','sdf','html','pdf')}
