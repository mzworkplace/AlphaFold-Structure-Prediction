"""Database page: manual CRUD for all curated databases (amino acids,
cancers/subtypes/receptors/targets, linkers, chelators, small molecules)
with search, add/edit dialogs and CSV/JSON import/export.
"""

from __future__ import annotations

import json
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QComboBox, QDialog, QDialogButtonBox,
                               QFileDialog, QFormLayout, QHBoxLayout,
                               QHeaderView, QLabel, QLineEdit, QListWidget,
                               QListWidgetItem, QMessageBox, QPushButton,
                               QTableWidget, QTableWidgetItem, QVBoxLayout,
                               QWidget)

from ..db import Database, TABLES
from ..i18n import tr

# Which logical database each physical table belongs to
GROUPS = [
    ("db.group_amino", ["amino_acids"]),
    ("db.group_cancer", ["receptors", "cancers"]),
    ("db.group_linkers", ["linkers"]),
    ("db.group_chelators", ["chelators"]),
    ("db.group_small", ["small_molecules"]),
]

# columns hidden in the grid (auto-computed or internal)
HIDDEN = {"id", "seed_order"}


class RowDialog(QDialog):
    """Generic add/edit dialog driven by table metadata."""

    def __init__(self, table: str, row: dict | None, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("db.edit_title", table=table))
        self.setMinimumWidth(560)
        self.table = table
        meta = TABLES.get(table, {})
        raw_cols = meta.get("columns", [])
        col_names = [c[0] if isinstance(c, (tuple, list)) else c
                     for c in raw_cols]
        edit_fields = meta.get("edit_fields") or [
            c for c in col_names if c not in ("mw", "logp", "charge_ph74")]
        self.fields: dict[str, QWidget] = {}
        form = QFormLayout(self)
        for col in edit_fields:
            value = "" if row is None else str(row.get(col, "") or "")
            widget = QLineEdit(value)
            widget.setPlaceholderText(col)
            self.fields[col] = widget
            form.addRow(QLabel(col), widget)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save
                                   | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)

    def values(self) -> dict:
        return {k: w.text().strip() for k, w in self.fields.items()}


class DatabasePage(QWidget):
    def __init__(self, db: Database, parent: QWidget | None = None):
        super().__init__(parent)
        self.db = db
        self.current_table = "amino_acids"
        self._build_ui()
        self.retranslate()

    def _build_ui(self) -> None:
        from PySide6.QtWidgets import QSplitter
        split = QSplitter(Qt.Orientation.Horizontal)

        left = QWidget()
        ll = QVBoxLayout(left)
        self.group_label = QLabel()
        self.group_combo = QComboBox()
        self.group_combo.currentIndexChanged.connect(self._on_group)
        ll.addWidget(self.group_combo)
        self.table_list = QListWidget()
        self.table_list.currentItemChanged.connect(self._on_table)
        ll.addWidget(self.table_list, stretch=1)
        self.search = QLineEdit()
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(lambda *_: self.reload())
        ll.addWidget(self.search)
        split.addWidget(left)

        right = QWidget()
        rl = QVBoxLayout(right)
        self.header = QLabel()
        self.header.setProperty("class", "H2")
        rl.addWidget(self.header)
        self.grid = QTableWidget()
        self.grid.setSelectionBehavior(
            QTableWidget.SelectionBehavior.SelectRows)
        self.grid.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.grid.horizontalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.Stretch)
        rl.addWidget(self.grid, stretch=1)

        buttons = QHBoxLayout()
        self.add_btn = QPushButton()
        self.edit_btn = QPushButton()
        self.del_btn = QPushButton()
        self.imp_csv_btn = QPushButton()
        self.imp_json_btn = QPushButton()
        self.exp_csv_btn = QPushButton()
        self.exp_json_btn = QPushButton()
        self.add_btn.clicked.connect(self.add_row)
        self.edit_btn.clicked.connect(self.edit_row)
        self.del_btn.clicked.connect(self.delete_row)
        self.imp_csv_btn.clicked.connect(lambda: self.import_rows("csv"))
        self.imp_json_btn.clicked.connect(lambda: self.import_rows("json"))
        self.exp_csv_btn.clicked.connect(lambda: self.export_rows("csv"))
        self.exp_json_btn.clicked.connect(lambda: self.export_rows("json"))
        for b in (self.add_btn, self.edit_btn, self.del_btn,
                  self.imp_csv_btn, self.imp_json_btn,
                  self.exp_csv_btn, self.exp_json_btn):
            buttons.addWidget(b)
        buttons.addStretch(1)
        rl.addLayout(buttons)
        split.addWidget(right)
        split.setStretchFactor(0, 1)
        split.setStretchFactor(1, 4)

        lay = QVBoxLayout(self)
        lay.addWidget(split)
        self._selected_id: int | None = None

    # ----------------------------------------------------------- i18n
    def retranslate(self) -> None:
        self.group_combo.clear()
        for key, _ in GROUPS:
            self.group_combo.addItem(tr(key))
        self._reload_table_list()
        self.search.setPlaceholderText(tr("db.search"))
        self.add_btn.setText(tr("db.add"))
        self.edit_btn.setText(tr("db.edit"))
        self.del_btn.setText(tr("db.delete"))
        self.imp_csv_btn.setText(tr("db.import_csv"))
        self.imp_json_btn.setText(tr("db.import_json"))
        self.exp_csv_btn.setText(tr("db.export_csv"))
        self.exp_json_btn.setText(tr("db.export_json"))
        self.reload()

    # -------------------------------------------------------- selection
    def _reload_table_list(self) -> None:
        idx = max(0, self.group_combo.currentIndex())
        _, tables = GROUPS[idx]
        current = self.current_table
        self.table_list.clear()
        for t in tables:
            item = QListWidgetItem(tr(f"db.table.{t}") if tr(
                f"db.table.{t}") != f"db.table.{t}" else t)
            item.setData(Qt.ItemDataRole.UserRole, t)
            self.table_list.addItem(item)
            if t == current:
                self.table_list.setCurrentItem(item)
        if self.table_list.currentRow() < 0 and self.table_list.count():
            self.table_list.setCurrentRow(0)

    def _on_group(self) -> None:
        self._reload_table_list()

    def _on_table(self, item: QListWidgetItem | None, *_args) -> None:
        if item is None:
            return
        self.current_table = item.data(Qt.ItemDataRole.UserRole)
        self.reload()

    # ------------------------------------------------------------ grid
    def reload(self) -> None:
        table = self.current_table
        rows = self.db.list_rows(table, search=self.search.text().strip())
        meta = TABLES.get(table, {})
        raw_cols = meta.get("columns", [])
        col_names = [c[0] if isinstance(c, (tuple, list)) else c
                     for c in raw_cols]
        col_labels = [c[1] if isinstance(c, (tuple, list)) and len(c) > 1
                      else (c[0] if isinstance(c, (tuple, list)) else c)
                      for c in raw_cols]
        keep = [(n, l) for n, l in zip(col_names, col_labels)
                if n not in HIDDEN]
        self.grid.setColumnCount(len(keep))
        self.grid.setHorizontalHeaderLabels([l for _, l in keep])
        self.grid.setRowCount(len(rows))
        for r, row in enumerate(rows):
            for c, (col, _) in enumerate(keep):
                val = str(row.get(col, "") if row.get(col) is not None else "")
                item = QTableWidgetItem(val)
                item.setData(Qt.ItemDataRole.UserRole, row.get("id"))
                self.grid.setItem(r, c, item)
        self.header.setText(
            f"{tr(f'db.table.{table}') if tr(f'db.table.{table}') != f'db.table.{table}' else table}"
            f"  —  {len(rows)} {tr('db.rows')}")
        self.grid.resizeColumnsToContents()

    def _selected_row_id(self) -> int | None:
        r = self.grid.currentRow()
        if r < 0:
            return None
        item = self.grid.item(r, 0)
        return item.data(Qt.ItemDataRole.UserRole) if item else None

    # ------------------------------------------------------------- CRUD
    def add_row(self) -> None:
        dlg = RowDialog(self.current_table, None, self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        try:
            self.db.insert(self.current_table, dlg.values())
            self.reload()
        except Exception as exc:
            QMessageBox.critical(self, tr("db.error"), str(exc))

    def edit_row(self) -> None:
        rid = self._selected_row_id()
        if rid is None:
            QMessageBox.information(self, tr("db.error"), tr("db.pick_row"))
            return
        row = self.db.get_row(self.current_table, rid)
        if not row:
            return
        dlg = RowDialog(self.current_table, row, self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        try:
            self.db.update(self.current_table, rid, dlg.values())
            self.reload()
        except Exception as exc:
            QMessageBox.critical(self, tr("db.error"), str(exc))

    def delete_row(self) -> None:
        rid = self._selected_row_id()
        if rid is None:
            QMessageBox.information(self, tr("db.error"), tr("db.pick_row"))
            return
        if QMessageBox.question(self, tr("db.delete"),
                                tr("db.confirm_delete")) != \
                QMessageBox.StandardButton.Yes:
            return
        try:
            self.db.delete(self.current_table, rid)
            self.reload()
        except Exception as exc:
            QMessageBox.critical(self, tr("db.error"), str(exc))

    # ------------------------------------------------------ import/export
    def import_rows(self, kind: str) -> None:
        pattern = "CSV (*.csv)" if kind == "csv" else "JSON (*.json)"
        fname, _ = QFileDialog.getOpenFileName(self, tr("db.import"), "",
                                               pattern)
        if not fname:
            return
        try:
            text = Path(fname).read_text(encoding="utf-8-sig")
            if kind == "csv":
                import csv as _csv
                rows = list(_csv.DictReader(text.splitlines()))
            else:
                payload = json.loads(text)
                rows = payload if isinstance(payload, list) else payload.get(
                    "rows", [])
            n = self.db.import_rows(self.current_table, rows)
            QMessageBox.information(self, tr("db.import"),
                                    tr("db.import_done", n=n))
            self.reload()
        except Exception as exc:
            QMessageBox.critical(self, tr("db.error"), str(exc))

    def export_rows(self, kind: str) -> None:
        ext = "csv" if kind == "csv" else "json"
        fname, _ = QFileDialog.getSaveFileName(
            self, tr("db.export"), f"{self.current_table}.{ext}",
            f"*.{ext}")
        if not fname:
            return
        try:
            if kind == "csv":
                content = self.db.export_csv(self.current_table)
            else:
                content = self.db.export_json(self.current_table)
            Path(fname).write_text(content, encoding="utf-8-sig"
                                   if kind == "csv" else "utf-8")
            QMessageBox.information(self, tr("db.export"),
                                    tr("db.export_done", path=Path(fname).name))
        except Exception as exc:
            QMessageBox.critical(self, tr("db.error"), str(exc))
