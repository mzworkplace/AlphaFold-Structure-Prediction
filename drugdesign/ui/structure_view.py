"""Structure views: RDKit 2D SVG depiction and an interactive pyqtgraph/OpenGL
3D viewer. Both are real molecular renderings computed locally; the 3D view
embeds coordinates with RDKit's ETKDG and MMFF relaxation.
"""

from __future__ import annotations
from .workers import Tasks

from PySide6.QtCore import Qt, QTimer
from PySide6.QtSvgWidgets import QSvgWidget
from PySide6.QtWidgets import (QHBoxLayout, QLabel, QPushButton, QSizePolicy,
                               QVBoxLayout, QWidget)

# CPK-ish element colours (r, g, b)
_ELEMENT_COLORS = {
    1: (0.90, 0.90, 0.90),   # H
    6: (0.35, 0.35, 0.35),   # C
    7: (0.18, 0.31, 0.90),   # N
    8: (0.90, 0.16, 0.16),   # O
    9: (0.20, 0.80, 0.35),   # F
    15: (1.00, 0.55, 0.10),  # P
    16: (0.95, 0.80, 0.20),  # S
    17: (0.20, 0.85, 0.35),  # Cl
    53: (0.55, 0.20, 0.70),  # I
    26: (0.85, 0.45, 0.20),  # Fe
    67: (0.00, 1.00, 0.60),  # Ho
    68: (0.00, 0.90, 0.55),  # Er
    69: (0.00, 0.80, 0.50),  # Tm
    65: (0.00, 1.00, 0.70),  # Tb
    70: (0.00, 0.75, 0.45),  # Yb
    22: (0.75, 0.75, 0.75),  # Ti
    28: (0.40, 0.70, 0.40),  # Ni
    29: (0.75, 0.45, 0.20),  # Cu
    30: (0.55, 0.55, 0.75),  # Zn
    74: (0.45, 0.45, 0.85),  # W
}


def svg_2d(smiles: str, width: int = 460, height: int = 320) -> str:
    """Render a molecule to an SVG document string (RDKit MolDraw2DSVG)."""
    from rdkit import Chem
    mol = Chem.MolFromSmiles(smiles) if smiles else None
    if mol is None:
        return ""
    try:
        from rdkit.Chem.Draw import rdMolDraw2D
        drawer = rdMolDraw2D.MolDraw2DSVG(width, height)
        opts = drawer.drawOptions()
        opts.addStereoAnnotation = True
        opts.bondLineWidth = 1.4
        rdMolDraw2D.PrepareAndDrawMolecule(drawer, mol)
        drawer.FinishDrawing()
        return drawer.GetDrawingText()
    except Exception:
        return ""


class Structure2DView(QWidget):
    """Scrollable widget showing the2D depiction of a SMILES string."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self._svg = QSvgWidget(self)
        self._svg.setSizePolicy(QSizePolicy.Policy.Expanding,
                                QSizePolicy.Policy.Expanding)
        self._placeholder = QLabel(self._placeholder_text())
        self._placeholder.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._placeholder.setWordWrap(True)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self._svg)
        lay.addWidget(self._placeholder)
        self.tasks = Tasks(self)
        self._revision = 0
        self.set_smiles("")

    def _placeholder_text(self) -> str:
        from drugdesign.i18n import tr
        return tr("viewer.no_2d")

    def set_smiles(self, smiles: str) -> None:
        self._revision += 1
        revision = self._revision
        self._svg.hide()
        self._placeholder.setText('Rendering…' if smiles else self._placeholder_text())
        self._placeholder.show()
        if smiles:
            self.tasks.submit(lambda: svg_2d(smiles), lambda doc: self._loaded(revision, doc),
                              lambda _: self._loaded(revision, ''))

    def _loaded(self, revision, doc):
        if revision != self._revision:
            return
        if doc:
            self._svg.load(doc.encode('utf-8'))
            self._svg.show()
            self._placeholder.hide()
        else:
            self._placeholder.setText(self._placeholder_text())

    def retranslate(self) -> None:
        if self._placeholder.isVisible():
            self._placeholder.setText(self._placeholder_text())


class Structure3DView(QWidget):
    """Interactive3D viewer: RDKit ETKDG embedding + pyqtgraph/OpenGL."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        from drugdesign.i18n import tr
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        top = QHBoxLayout()
        self._info = QLabel("")
        self._info.setWordWrap(True)
        self._btn = QPushButton(tr("viewer.generate_3d"))
        self._btn.clicked.connect(self._generate)
        top.addWidget(self._info, stretch=1)
        top.addWidget(self._btn)
        lay.addLayout(top)
        self._host = QWidget()
        self._host_layout = QVBoxLayout(self._host)
        self._host_layout.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self._host, stretch=1)
        self._gl = None
        self._smiles = ""
        self._coords = None
        self.tasks = Tasks(self)
        self._revision = 0
        self.auto_timer=QTimer(self);self.auto_timer.setSingleShot(True)
        self.auto_timer.timeout.connect(lambda:self._auto_generate(self._revision))

    def set_smiles(self, smiles: str) -> None:
        self._revision += 1
        self._smiles = smiles or ""
        self._coords = None
        self.auto_timer.stop()
        self._clear_gl()
        from drugdesign.i18n import tr
        if not self._smiles:
            self._info.setText(tr("viewer.no_3d"))
            self._btn.hide()
            return
        self._btn.setEnabled(True)
        self._btn.show()
        self._info.setText("Preparing peptide 3D conformer…")
        self.auto_timer.start(0)

    def _auto_generate(self,revision):
        if revision!=self._revision or not self._smiles:return
        if self.tasks.jobs:
            self.auto_timer.start(100);return
        self._generate()

    def _clear_gl(self) -> None:
        if self._gl is not None:
            try:
                self._host_layout.removeWidget(self._gl)
                self._gl.deleteLater()
            except Exception:
                pass
            self._gl = None

    @staticmethod
    def _embed(smiles):
        from rdkit import Chem
        mol = Chem.MolFromSmiles(smiles)
        if mol is None:
            return None, None
        if mol.GetNumHeavyAtoms() > 500:
            raise ValueError("3D preview limited to 500 heavy atoms. Export larger structures for dedicated conformer tools.")
        mol = Chem.AddHs(mol)
        try:
            from rdkit.Chem import AllChem
            params = AllChem.ETKDGv3()
            params.randomSeed = 42
            params.timeout = 20
            params.maxIterations = 500
            if AllChem.EmbedMolecule(mol, params) != 0:
                params.useRandomCoords = True
                if AllChem.EmbedMolecule(mol, params) != 0:
                    return None, None
            try:
                AllChem.MMFFOptimizeMolecule(mol, maxIters=400)
            except Exception:
                try:
                    AllChem.UFFOptimizeMolecule(mol, maxIters=400)
                except Exception:
                    pass
        except Exception:
            return None, None
        conf = mol.GetConformer()
        pos = [[conf.GetAtomPosition(i).x,
                conf.GetAtomPosition(i).y,
                conf.GetAtomPosition(i).z] for i in range(mol.GetNumAtoms())]
        bonds = [(b.GetBeginAtomIdx(), b.GetEndAtomIdx(), str(b.GetBondType()))
                 for b in mol.GetBonds()]
        elements = [a.GetAtomicNum() for a in mol.GetAtoms()]
        return (pos, bonds), elements

    def _generate(self) -> None:
        if self.tasks.jobs:
            return
        self._btn.setEnabled(False)
        self._info.setText('Embedding 3D conformer in background…')
        smiles = self._smiles
        revision = self._revision
        self.tasks.submit(lambda: Structure3DView._embed(smiles),
                          lambda result: self._embedded(revision, result), lambda message:self._failed_current(revision,message))

    def _failed_current(self,revision,message):
        if revision==self._revision:self._failed(message)

    def _failed(self, message):
        self._info.setText(message)
        self._btn.setEnabled(True)

    def _embedded(self, revision, result):
        from drugdesign.i18n import tr
        if revision != self._revision:
            return
        geometry, elements = result
        if geometry is None:
            self._info.setText(tr("viewer.failed"))
            self._btn.setEnabled(True)
            return
        self._coords=(geometry,elements)
        pos, bonds = geometry
        try:
            import numpy as np
            import pyqtgraph as pg
            import pyqtgraph.opengl as gl
        except Exception as exc:
            from drugdesign.i18n import tr
            self._info.setText(f"{tr('viewer.no_opengl')}: {exc}")
            self._btn.setEnabled(True)
            return
        try:
            self._clear_gl()
            view = gl.GLViewWidget()
            view.setMinimumHeight(320)
            view.setCameraPosition(distance=max(12.0, len(pos) * 1.1),
                                   elevation=18, azimuth=35)
            grid = gl.GLGridItem()
            grid.setSize(40, 40)
            grid.setSpacing(2, 2)
            view.addItem(grid)
            pts = np.array(pos, dtype=float)
            # bonds as lines
            verts, colors = [], []
            for i, j, btype in bonds:
                c = (0.55, 0.55, 0.55, 0.9)
                if btype == "DOUBLE":
                    c = (0.75, 0.35, 0.35, 0.9)
                elif btype == "AROMATIC":
                    c = (0.85, 0.65, 0.25, 0.9)
                elif btype == "TRIPLE":
                    c = (0.45, 0.45, 0.85, 0.9)
                verts += [[pts[i], pts[j]]]
                colors += [c, c]
            if verts:
                line = gl.GLLinePlotItem(pos=np.array(verts),
                                         color=np.array(colors),
                                         width=2, antialias=True)
                view.addItem(line)
            # atoms as coloured points
            colors = np.array(
                [_ELEMENT_COLORS.get(z, (0.8, 0.2, 0.7)) for z in elements],
                dtype=float)
            colors = np.hstack([colors, np.full((len(colors), 1), 0.95)])
            sizes = np.array(
                [70 if z == 6 else 110 for z in elements], dtype=float)
            scatter = gl.GLScatterPlotItem(pos=pts, color=colors, size=sizes,
                                           pxMode=True)
            view.addItem(scatter)
            self._gl = view
            self._host_layout.addWidget(view)
            formula = "conformer (not a bound pose)"
            self._info.setText(
                f"3D: {formula} · ETKDG + MMFF · "
                f"{len(pos)} atoms (incl. H) · drag = rotate, scroll = zoom")
        except Exception as exc:
            from drugdesign.i18n import tr
            self._info.setText(f"{tr('viewer.failed')}: {exc}")
        self._btn.setEnabled(True)

    def retranslate(self) -> None:
        from drugdesign.i18n import tr
        if not self._smiles:
            self._info.setText(tr("viewer.no_3d"))
        elif self._gl is None:
            self._info.setText(tr("viewer.press_generate"))
        self._btn.setText(tr("viewer.generate_3d"))
