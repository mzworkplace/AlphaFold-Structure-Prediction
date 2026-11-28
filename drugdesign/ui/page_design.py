"""Design page: request form, ranked candidate table, scientific rationale,
descriptor panel,2D/3D structure views and exporters.
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QComboBox, QFileDialog, QFormLayout, QGroupBox,
                               QHBoxLayout, QLabel, QLineEdit, QMessageBox,
                               QPushButton, QSpinBox, QSplitter, QTabWidget,
                               QTableWidget, QTableWidgetItem, QTextBrowser,
                               QVBoxLayout, QWidget)

from .. import exporters
from ..db import Database
from ..engine import DesignEngine, DesignRequest
from ..i18n import tr
from .structure_view import Structure2DView, Structure3DView

_SCORE_KEYS = ("specificity", "pharmacophore", "stability", "pk",
               "synthesizability", "composite")


class DesignPage(QWidget):
    def __init__(self, db: Database, parent: QWidget | None = None):
        super().__init__(parent)
        self.db = db
        self.engine = DesignEngine(db)
        self.result: dict | None = None
        self._build_ui()
        self.retranslate()
        self._reload_cancers()

    # ------------------------------------------------------------------ UI
    def _build_ui(self) -> None:
        root = QVBoxLayout(self)

        # --- request form -------------------------------------------
        self.form_box = QGroupBox()
        form = QFormLayout(self.form_box)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)

        self.cancer = QComboBox()
        self.subtype = QComboBox()
        self.application = QComboBox()
        self.construct = QComboBox()
        self.mechanism = QComboBox()
        self.stability = QComboBox()
        self.half_life = QComboBox()
        self.length = QSpinBox()
        self.length.setRange(0, 60)
        self.length.setSpecialValueText("auto")
        self.n_cand = QSpinBox()
        self.n_cand.setRange(1, 50)
        self.n_cand.setValue(10)

        self.cancer.currentTextChanged.connect(self._on_cancer_changed)
        self.subtype.currentTextChanged.connect(lambda *_: None)
        # fixed domain values (kept in English in every locale: the engine
        # matches on these exact strings)
        self.application.addItems(["Diagnostic", "Therapeutic", "Theranostic"])
        self.construct.addItems(["Peptide + Linker + Chelator",
                                 "Bare Peptide Only"])
        self.mechanism.addItems(["Agonist", "Antagonist"])
        self.stability.addItems(["High Metabolic Stability",
                                 "Standard Stability"])
        self.half_life.addItems(["Long Half-Life", "Short Half-Life"])
        self.application.setCurrentText("Theranostic")
        self.construct.setCurrentText("Peptide + Linker + Chelator")
        self.mechanism.setCurrentText("Antagonist")
        self.stability.setCurrentText("High Metabolic Stability")
        self.half_life.setCurrentText("Long Half-Life")

        form.addRow(self._lbl("design.cancer"), self.cancer)
        form.addRow(self._lbl("design.subtype"), self.subtype)
        form.addRow(self._lbl("design.application"), self.application)
        form.addRow(self._lbl("design.construct"), self.construct)
        form.addRow(self._lbl("design.mechanism"), self.mechanism)
        form.addRow(self._lbl("design.stability"), self.stability)
        form.addRow(self._lbl("design.half_life"), self.half_life)
        form.addRow(self._lbl("design.length"), self.length)
        form.addRow(self._lbl("design.n"), self.n_cand)

        self.run_btn = QPushButton()
        self.run_btn.clicked.connect(self.run_design)
        form.addRow(self.run_btn)
        root.addWidget(self.form_box)

        # --- results -------------------------------------------------
        splitter = QSplitter(Qt.Orientation.Vertical)
        self.table = QTableWidget()
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.itemSelectionChanged.connect(self._on_select)
        splitter.addWidget(self.table)

        self.detail_tabs = QTabWidget()
        self.rationale = QTextBrowser()
        self.detail_tabs.addTab(self.rationale, "")
        self.desc_table = QTableWidget()
        self.detail_tabs.addTab(self.desc_table, "")
        self.view2d = Structure2DView()
        self.detail_tabs.addTab(self.view2d, "")
        self.view3d = Structure3DView()
        self.detail_tabs.addTab(self.view3d, "")
        splitter.addWidget(self.detail_tabs)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 2)
        root.addWidget(splitter, stretch=1)

        # --- exports / AI -------------------------------------------
        bottom = QHBoxLayout()
        self.export_buttons: list[tuple[str, QPushButton]] = []
        for fmt in ("csv", "json", "sdf", "html", "pdf"):
            btn = QPushButton()
            btn.clicked.connect(lambda _=False, f=fmt: self.export(f))
            btn.setEnabled(False)
            self.export_buttons.append((fmt, btn))
            bottom.addWidget(btn)
        bottom.addStretch(1)
        self.ai_btn = QPushButton()
        self.ai_btn.clicked.connect(self.ai_enhance)
        self.ai_btn.setEnabled(False)
        bottom.addWidget(self.ai_btn)
        self.status = QLabel("")
        bottom.addWidget(self.status, stretch=2)
        root.addLayout(bottom)

    @staticmethod
    def _lbl(key: str) -> QLabel:
        lab = QLabel(tr(key))
        lab.setProperty("class", "FieldLabel")
        return lab

    # ----------------------------------------------------------- i18n
    def retranslate(self) -> None:
        self.form_box.setTitle(tr("design.form_title"))
        labels = {
            0: "design.cancer", 1: "design.subtype", 2: "design.application",
            3: "design.construct", 4: "design.mechanism", 5: "design.stability",
            6: "design.half_life", 7: "design.length", 8: "design.n",
        }
        form = self.form_box.layout()
        for row, key in labels.items():
            item = form.itemAt(row, QFormLayout.ItemRole.LabelRole)
            if item is not None and item.widget():
                item.widget().setText(tr(key))
        self.run_btn.setText(tr("design.run"))
        cols = ["design.col_rank", "design.col_receptor", "design.col_motif",
                "design.col_sequence", "design.col_composite",
                "design.col_specificity", "design.col_pharm",
                "design.col_stability", "design.col_pk", "design.col_synth",
                "design.col_mw", "design.col_charge", "design.col_gravy",
                "design.col_clearance", "design.col_linker",
                "design.col_chelator", "design.col_isotope"]
        self.table.setColumnCount(len(cols))
        self.table.setHorizontalHeaderLabels([tr(c) for c in cols])
        self.detail_tabs.setTabText(0, tr("design.tab_rationale"))
        self.detail_tabs.setTabText(1, tr("design.tab_descriptors"))
        self.detail_tabs.setTabText(2, tr("design.tab_2d"))
        self.detail_tabs.setTabText(3, tr("design.tab_3d"))
        fmt_names = {"csv": "design.export_csv", "json": "design.export_json",
                     "sdf": "design.export_sdf", "html": "design.export_html",
                     "pdf": "design.export_pdf"}
        for fmt, btn in self.export_buttons:
            btn.setText(tr(fmt_names[fmt]))
        self.ai_btn.setText(tr("design.ai_enhance"))
        self._reload_cancers()
        self.view2d.retranslate()
        self.view3d.retranslate()

    # --------------------------------------------------------- data load
    def _reload_cancers(self) -> None:
        current = self.cancer.currentText()
        self.cancer.blockSignals(True)
        self.cancer.clear()
        for name in self.db.list_cancers():
            self.cancer.addItem(name)
        if current:
            idx = self.cancer.findText(current)
            if idx >= 0:
                self.cancer.setCurrentIndex(idx)
        self.cancer.blockSignals(False)
        self._on_cancer_changed(self.cancer.currentText())

    def _on_cancer_changed(self, cancer: str) -> None:
        self.subtype.clear()
        if not cancer:
            return
        rows = self.db.list_subtypes(cancer)
        for r in rows:
            label = r.get("name") or r.get("subtype") or ""
            if r.get("description"):
                label = f"{label} — {r['description']}"
            self.subtype.addItem(label, r.get("name") or r.get("subtype") or "")

    # ------------------------------------------------------------- run
    def _current_request(self) -> DesignRequest:
        subtype = self.subtype.currentData() or self.subtype.currentText()
        # strip " — description" if present
        subtype = str(subtype).split(" — ")[0].strip()
        length = self.length.value() or None
        return DesignRequest(
            cancer=self.cancer.currentText(),
            subtype=subtype,
            application=self.application.currentText(),
            construct=self.construct.currentText(),
            mechanism=self.mechanism.currentText(),
            stability=self.stability.currentText(),
            half_life=self.half_life.currentText(),
            length=length,
            n_candidates=self.n_cand.value(),
        )

    def run_design(self) -> None:
        from PySide6.QtWidgets import QApplication
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        self.status.setText(tr("design.running"))
        QApplication.processEvents()
        try:
            req = self._current_request()
            res = self.engine.design(req)
        except Exception as exc:
            QApplication.restoreOverrideCursor()
            QMessageBox.critical(self, tr("design.error"), str(exc))
            self.status.setText("")
            return
        QApplication.restoreOverrideCursor()
        self.result = res
        self._fill_table(res)
        for _, btn in self.export_buttons:
            btn.setEnabled(bool(res["candidates"]))
        self.ai_btn.setEnabled(bool(res["candidates"]))
        n = len(res["candidates"])
        msg = tr("design.done", n=n)
        if res["errors"]:
            msg += "  ·  " + tr("design.done_errors", n=len(res["errors"]))
        self.status.setText(msg)
        if res["candidates"]:
            self.table.selectRow(0)

    def _fill_table(self, res: dict) -> None:
        cands = res["candidates"]
        self.table.setRowCount(len(cands))
        for r, c in enumerate(cands):
            d = c.descriptors
            values = [
                str(c.rank), c.receptor, c.motif_name, c.sequence,
                f"{c.scores.get('composite', 0):.3f}",
                f"{c.scores.get('specificity', 0):.3f}",
                f"{c.scores.get('pharmacophore', 0):.3f}",
                f"{c.scores.get('stability', 0):.3f}",
                f"{c.scores.get('pk', 0):.3f}",
                f"{c.scores.get('synthesizability', 0):.3f}",
                str(d.get("mw", "")), str(d.get("net_charge_74", "")),
                str(d.get("gravy", "")), str(d.get("clearance_class", "")),
                c.linker, c.chelator, c.isotope,
            ]
            for col, val in enumerate(values):
                item = QTableWidgetItem(val)
                if col == 4:  # composite highlight
                    item.setForeground(
                        Qt.GlobalColor.darkGreen if c.scores.get("composite", 0) >= 0.8
                        else Qt.GlobalColor.darkYellow)
                self.table.setItem(r, col, item)
        self.table.resizeColumnsToContents()
        self.table.horizontalHeader().setStretchLastSection(True)

    # ---------------------------------------------------------- detail
    def _on_select(self) -> None:
        if not self.result:
            return
        row = self.table.currentRow()
        cands = self.result["candidates"]
        if not (0 <= row < len(cands)):
            return
        c = cands[row]
        weights = self.result.get("weights", {})
        html = [f"<h3>#{c.rank} · {c.receptor} · {c.motif_name}</h3>"]
        for section, text in c.rationale.items():
            title = tr(f"design.rat.{section}") if tr(
                f"design.rat.{section}") != f"design.rat.{section}" else section
            html.append(f"<h4>{title}</h4><p>{text}</p>")
        html.append("<h4>" + tr("design.rat.scores_table") + "</h4><table "
                    "border='1' cellpadding='4' style='border-collapse:collapse'>"
                    "<tr><th align=left>component</th><th>value</th>"
                    "<th>weight</th><th>contribution</th></tr>")
        for k in ("specificity", "pharmacophore", "stability", "pk",
                  "synthesizability"):
            v = c.scores.get(k, 0.0)
            html.append(f"<tr><td>{k}</td><td>{v:.3f}</td>"
                        f"<td>{weights.get(k, 0):.2f}</td>"
                        f"<td>{weights.get(k, 0) * v:.3f}</td></tr>")
        html.append(f"<tr><td><b>COMPOSITE</b></td>"
                    f"<td colspan=3><b>{c.scores.get('composite', 0):.4f}</b>"
                    "</td></tr></table>")
        if c.notes:
            html.append("<p><i>" + " · ".join(c.notes) + "</i></p>")
        self.rationale.setHtml("".join(html))

        d = c.descriptors
        rows = [
            ("MW", d.get("mw")), ("Exact mass", d.get("exact_mass")),
            ("Formula", d.get("formula")), ("pI", d.get("pi")),
            ("Net charge pH 7.4", d.get("net_charge_74")),
            ("GRAVY", d.get("gravy")),
            ("Instability index", d.get("instability_index")),
            ("Aromaticity", d.get("aromaticity")),
            ("Aliphatic index", d.get("aliphatic_index")),
            ("cLogP", d.get("logp")), ("TPSA", d.get("tpsa")),
            ("H-bond donors", d.get("hbd")), ("H-bond acceptors", d.get("hba")),
            ("Rotatable bonds", d.get("rotatable_bonds")),
            ("Aggregation risk", d.get("aggregation_risk")),
            ("Clearance class", d.get("clearance_class")),
            ("Half-life band", d.get("half_life_band")),
            ("ProtParam projection", d.get("protParam_projection")),
        ]
        self.desc_table.setColumnCount(2)
        self.desc_table.setHorizontalHeaderLabels(
            [tr("design.desc_prop"), tr("design.desc_value")])
        self.desc_table.setRowCount(len(rows))
        for i, (k, v) in enumerate(rows):
            self.desc_table.setItem(i, 0, QTableWidgetItem(k))
            self.desc_table.setItem(i, 1, QTableWidgetItem(str(v)))
        self.desc_table.resizeColumnsToContents()

        smiles = c.conjugate_smiles or c.smiles
        self.view2d.set_smiles(smiles)
        self.view3d.set_smiles(smiles)

    # ---------------------------------------------------------- export
    def export(self, fmt: str) -> None:
        if not self.result:
            return
        ext = {"csv": "csv", "json": "json", "sdf": "sdf",
               "html": "html", "pdf": "pdf"}[fmt]
        fname, _ = QFileDialog.getSaveFileName(
            self, tr(f"design.export_{fmt}"), f"drugdesign_report.{ext}",
            f"*.{ext}")
        if not fname:
            return
        try:
            if fmt == "csv":
                exporters.export_csv(self.result, fname)
            elif fmt == "json":
                exporters.export_json(self.result, fname)
            elif fmt == "sdf":
                exporters.export_sdf(self.result, fname)
            elif fmt == "html":
                exporters.export_html(self.result, fname)
            elif fmt == "pdf":
                exporters.export_pdf(self.result, fname)
            self.status.setText(tr("design.exported", path=Path(fname).name))
        except Exception as exc:
            QMessageBox.critical(self, tr("design.error"), str(exc))

    # -------------------------------------------------------------- AI
    def ai_enhance(self) -> None:
        if not self.result:
            return
        row = self.table.currentRow()
        cands = self.result["candidates"]
        if not (0 <= row < len(cands)):
            return
        from ..ai_client import enhance_rationale, load_settings
        c = cands[row]
        settings = load_settings()
        if not settings.get("enabled"):
            self.status.setText(tr("design.ai_disabled"))
            return
        self.status.setText(tr("design.ai_running"))
        from PySide6.QtWidgets import QApplication
        QApplication.processEvents()
        context = {
            "cancer": self.result["request"].cancer,
            "subtype": self.result["request"].subtype,
            "application": self.result["request"].application,
            "receptor": c.receptor, "motif": c.motif_name,
            "sequence": c.sequence, "scores": c.scores,
        }
        enhanced = enhance_rationale(c.rationale, context, settings)
        if enhanced is c.rationale:
            self.status.setText(tr("design.ai_failed"))
            return
        c.rationale = enhanced
        self._on_select()
        self.status.setText(tr("design.ai_ok"))
