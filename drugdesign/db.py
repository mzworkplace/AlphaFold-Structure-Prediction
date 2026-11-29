"""SQLite database layer: schema, curated seeding (with real chemistry
validation) and full manual CRUD used by the UI.

The database is created on first run in the per-user data directory and is
fully user-editable: every table supports Add / Edit / Delete / Import / Export
from the application UI.
"""

from __future__ import annotations

import csv
import io
import json
import sqlite3
from pathlib import Path
from typing import Any

from rdkit import Chem
from rdkit.Chem import Crippen, Descriptors

from . import seed_data
from .chem import (
    ResidueSpec,
    build_peptide,
    free_aa_smiles,
    mol_from_smiles,
    resolve_residue_tags,
    validate_smiles,
)
from .descriptors import charge_at_ph

SEED_VERSION = "1"

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (
    key TEXT PRIMARY KEY, value TEXT
);
CREATE TABLE IF NOT EXISTS amino_acids (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL, code3 TEXT NOT NULL UNIQUE, code1 TEXT,
    category TEXT, enantiomer TEXT, backbone_kind TEXT,
    sidechain TEXT, ca_tag TEXT, cb_tag TEXT,
    smiles TEXT, mw REAL, pka_json TEXT,
    hydrophobicity REAL, hydrophobicity_source TEXT,
    charge_ph74 REAL, protease_notes TEXT, notes TEXT
);
CREATE TABLE IF NOT EXISTS receptors (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE, full_name TEXT, family TEXT,
    expression_profile TEXT, specificity REAL,
    suitability TEXT, internalization TEXT, notes TEXT
);
CREATE TABLE IF NOT EXISTS cancers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE
);
CREATE TABLE IF NOT EXISTS cancer_subtypes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    cancer_id INTEGER NOT NULL REFERENCES cancers(id) ON DELETE CASCADE,
    name TEXT NOT NULL, description TEXT,
    UNIQUE(cancer_id, name)
);
CREATE TABLE IF NOT EXISTS subtype_targets (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    subtype_id INTEGER NOT NULL REFERENCES cancer_subtypes(id) ON DELETE CASCADE,
    receptor_id INTEGER NOT NULL REFERENCES receptors(id) ON DELETE CASCADE,
    motif_name TEXT, motif_sequence TEXT, motif_smiles TEXT, mechanism TEXT,
    optimal_length INTEGER, reference_notes TEXT
);
CREATE TABLE IF NOT EXISTS linkers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE, smiles TEXT,
    linker_class TEXT, spacer_length TEXT, pk_role TEXT,
    application TEXT, logp REAL, mw REAL, notes TEXT
);
CREATE TABLE IF NOT EXISTS chelators (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE, smiles TEXT, denticity INTEGER,
    isotopes TEXT, labeling TEXT, application TEXT,
    logp REAL, mw REAL, notes TEXT
);
CREATE TABLE IF NOT EXISTS small_molecules (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE, smiles TEXT, category TEXT,
    target TEXT, logp REAL, mw REAL, notes TEXT
);
CREATE INDEX IF NOT EXISTS idx_subtargets_subtype ON subtype_targets(subtype_id);
CREATE INDEX IF NOT EXISTS idx_subtargets_receptor ON subtype_targets(receptor_id);
CREATE INDEX IF NOT EXISTS idx_subtypes_cancer ON cancer_subtypes(cancer_id);
"""

# ---------------------------------------------------------------------------
# UI-facing table metadata (labels are i18n keys; en fallback is the label)
# ---------------------------------------------------------------------------

TABLES: dict[str, dict[str, Any]] = {
    "amino_acids": {
        "label": "Amino Acids",
        "columns": [
            ("name", "Name", "str"), ("code3", "Code 3", "str"),
            ("code1", "Code", "str"), ("category", "Category", "str"),
            ("enantiomer", "Stereo", "str"), ("smiles", "SMILES", "smiles"),
            ("mw", "MW", "float"), ("hydrophobicity", "Hydropathy", "float"),
            ("charge_ph74", "Charge @7.4", "float"),
            ("protease_notes", "Protease resistance", "text"),
            ("notes", "Notes", "text"),
        ],
        "edit_fields": [
            "name", "code3", "code1", "category", "enantiomer", "smiles",
            "pka_json", "hydrophobicity", "hydrophobicity_source",
            "protease_notes", "notes",
        ],
        "search_cols": ["name", "code3", "code1", "category", "notes"],
    },
    "receptors": {
        "label": "Receptors & Biomarkers",
        "columns": [
            ("name", "Receptor", "str"), ("full_name", "Full name", "str"),
            ("family", "Family", "str"), ("specificity", "Specificity", "float"),
            ("suitability", "Suitability", "str"),
            ("internalization", "Internalization", "str"),
            ("expression_profile", "Expression profile", "text"),
            ("notes", "Notes", "text"),
        ],
        "edit_fields": [
            "name", "full_name", "family", "expression_profile",
            "specificity", "suitability", "internalization", "notes",
        ],
        "search_cols": ["name", "full_name", "family", "notes"],
    },
    "cancers": {
        "label": "Cancers & Targets",
        "columns": [
            ("cancer", "Cancer", "str"), ("subtype", "Subtype", "str"),
            ("receptor", "Receptor", "str"),
            ("motif_name", "Reference motif", "str"),
            ("motif_sequence", "Sequence", "text"),
            ("motif_smiles", "Motif SMILES", "smiles"),
            ("mechanism", "Mechanism", "str"),
            ("optimal_length", "Opt. len", "int"),
            ("reference_notes", "Reference notes", "text"),
        ],
        "edit_fields": [
            "cancer", "subtype", "description", "receptor", "motif_name",
            "motif_sequence", "motif_smiles", "mechanism", "optimal_length", "reference_notes",
        ],
        "search_cols": ["cancer", "subtype", "receptor", "motif_name", "motif_sequence"],
    },
    "linkers": {
        "label": "Linkers",
        "columns": [
            ("name", "Name", "str"), ("linker_class", "Class", "str"),
            ("spacer_length", "Spacer", "str"), ("pk_role", "PK role", "str"),
            ("application", "Application", "str"), ("smiles", "SMILES", "smiles"),
            ("logp", "cLogP", "float"), ("mw", "MW", "float"),
            ("notes", "Notes", "text"),
        ],
        "edit_fields": [
            "name", "smiles", "linker_class", "spacer_length", "pk_role",
            "application", "notes",
        ],
        "search_cols": ["name", "linker_class", "pk_role", "notes"],
    },
    "chelators": {
        "label": "Chelators",
        "columns": [
            ("name", "Name", "str"), ("denticity", "Denticity", "int"),
            ("isotopes", "Radioisotopes", "str"),
            ("application", "Application", "str"),
            ("labeling", "Labeling conditions", "str"),
            ("smiles", "SMILES", "smiles"), ("mw", "MW", "float"),
            ("notes", "Notes", "text"),
        ],
        "edit_fields": [
            "name", "smiles", "denticity", "isotopes", "labeling",
            "application", "notes",
        ],
        "search_cols": ["name", "isotopes", "application", "notes"],
    },
    "small_molecules": {
        "label": "Small Molecules",
        "columns": [
            ("name", "Name", "str"), ("category", "Category", "str"),
            ("target", "Target", "str"), ("smiles", "SMILES", "smiles"),
            ("logp", "cLogP", "float"), ("mw", "MW", "float"),
            ("notes", "Notes", "text"),
        ],
        "edit_fields": ["name", "smiles", "category", "target", "notes"],
        "search_cols": ["name", "category", "target", "notes"],
    },
}


def _expected_cips(row: dict) -> list[str]:
    kind = row.get("kind") or row.get("backbone_kind")
    if kind in ("glycine", "aib", "beta"):
        return []
    code = row.get("code3", "")
    base = list(seed_data._L_CIP.get(code, seed_data._DEFAULT_L_CIP))
    # special-case: base code keys use the canonical residue name
    en = row.get("enantiomer", "L")
    if en == "D":
        return ["R" if x == "S" else "S" for x in base]
    if en == "none":
        return []
    return base


def _charge_from_pka(pka: dict, ph: float = 7.4) -> float:
    return charge_at_ph(pka, ph)


def _props_from_smiles(smiles: str) -> tuple[float, float]:
    mol = mol_from_smiles(smiles)
    if mol is None:
        return 0.0, 0.0
    return round(Descriptors.MolWt(mol), 2), round(Crippen.MolLogP(mol), 2)


class Database:
    """Thin wrapper over sqlite3 with CRUD + seeding + query helpers."""

    def __init__(self, path: str | Path | None = None):
        from .resources import database_path
        self.path = Path(path) if path else database_path()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._batch = False
        self.conn = sqlite3.connect(str(self.path), timeout=15)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys = ON")
        self.conn.executescript(SCHEMA)
        # Additive v1 migration preserves user-curated records.
        if 'motif_smiles' not in {r[1] for r in self.conn.execute('PRAGMA table_info(subtype_targets)')}:
            self.conn.execute('ALTER TABLE subtype_targets ADD COLUMN motif_smiles TEXT')
        self._commit()
        self._seed_if_needed()
        # Narrow migration: fix only the historical seeded Arg sidechain, preserving IDs/user edits.
        if not self.conn.execute("SELECT 1 FROM meta WHERE key='arginine_connectivity_v2'").fetchone():
            for row in self.conn.execute("SELECT * FROM amino_acids WHERE code3 IN ('Arg','DArg') AND sidechain='CCNC(N)=N'").fetchall():
                corrected=dict(row);corrected['sidechain']='CCCNC(N)=N'
                smiles=free_aa_smiles(corrected);mw,_=_props_from_smiles(smiles)
                self.conn.execute("UPDATE amino_acids SET sidechain=?,smiles=?,mw=? WHERE id=?",('CCCNC(N)=N',smiles,mw,row['id']))
            self.conn.execute("INSERT INTO meta(key,value) VALUES('arginine_connectivity_v2','1')")
            self._commit()

    def _commit(self):
        if not self._batch:
            self.conn.commit()

    def insert_batch(self, table, rows):
        """All-or-nothing approved assistant proposals. No generated SQL accepted."""
        if table not in TABLES or not isinstance(rows, list) or not 1 <= len(rows) <= 50:
            raise ValueError("Invalid table or batch size (1–50).")
        allowed = {c[0] for c in TABLES[table]['columns']} - {'id'}
        for row in rows:
            if not isinstance(row, dict) or set(row) - allowed:
                raise ValueError("Unknown database fields; inspect the proposal schema.")
            if not row.get('notes') and not row.get('reference_notes'):
                raise ValueError("Each AI entry requires provenance in notes/reference_notes.")
            chemical_smiles = row.get("smiles") or row.get("motif_smiles")
            if chemical_smiles:
                ok, error = validate_smiles(chemical_smiles)
                if not ok:
                    raise ValueError('Invalid proposal SMILES: '+error)
            elif 'smiles' in allowed:
                raise ValueError('A valid SMILES is required for chemical entries.')
        self.conn.execute('BEGIN IMMEDIATE')
        self._batch = True
        try:
            ids = [self.insert(table, row) for row in rows]
            self.conn.commit()
            return ids
        except Exception:
            self.conn.rollback()
            raise
        finally:
            self._batch = False

    # -- seeding ---------------------------------------------------------
    def _seed_if_needed(self) -> None:
        cur = self.conn.execute("SELECT value FROM meta WHERE key='seed_version'")
        row = cur.fetchone()
        if row and row["value"] == SEED_VERSION:
            return
        if row is None:
            n = self.conn.execute("SELECT COUNT(*) c FROM amino_acids").fetchone()["c"]
            if n:
                # user database without meta row: adopt it
                self.conn.execute(
                    "INSERT OR REPLACE INTO meta(key,value) VALUES('seed_version',?)",
                    (SEED_VERSION,),
                )
                self._commit()
                return
        self.seed()
        self.conn.execute(
            "INSERT OR REPLACE INTO meta(key,value) VALUES('seed_version',?)",
            (SEED_VERSION,),
        )
        self._commit()

    def seed(self) -> None:
        """Populate all tables from the curated seed data (idempotent)."""
        problems: list[str] = []

        # --- amino acids ------------------------------------------------
        rows_by_code: dict[str, dict] = {}
        for a in seed_data.AMINO_ACIDS:
            expected = _expected_cips(a)
            try:
                ca_tag, cb_tag = resolve_residue_tags(a["kind"], a.get("sidechain"), expected)
            except ValueError as exc:
                problems.append(f"{a['code3']}: {exc}")
                ca_tag, cb_tag = "@@", None
            row = dict(a)
            row["ca_tag"] = ca_tag
            row["cb_tag"] = cb_tag
            if row.get("sidechain") and cb_tag and "{ctag}" in row["sidechain"]:
                row["sidechain"] = row["sidechain"].replace("{ctag}", cb_tag)
            smiles = free_aa_smiles(row)
            ok, msg = validate_smiles(smiles)
            if not ok:
                problems.append(f"{a['code3']}: invalid free AA SMILES ({msg}): {smiles}")
            mw, _ = _props_from_smiles(smiles) if ok else (0.0, 0.0)
            charge = _charge_from_pka(a.get("pka") or {})
            kd_src = "Kyte-Doolittle 1982" if a.get("category") == "standard" else "analogue-estimated"
            self.conn.execute(
                """INSERT OR REPLACE INTO amino_acids
                (name,code3,code1,category,enantiomer,backbone_kind,sidechain,
                 ca_tag,cb_tag,smiles,mw,pka_json,hydrophobicity,
                 hydrophobicity_source,charge_ph74,protease_notes,notes)
                 VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    a["name"], a["code3"], a.get("code1"), a.get("category"),
                    a.get("enantiomer"), a.get("kind"), row.get("sidechain"),
                    ca_tag, cb_tag, smiles, mw,
                    json.dumps(a.get("pka") or {}),
                    a.get("kd"), kd_src, round(charge, 3),
                    a.get("protease_notes"), a.get("notes"),
                ),
            )
            rows_by_code[a["code3"]] = row

        # --- receptors --------------------------------------------------
        for r in seed_data.RECEPTORS:
            self.conn.execute(
                """INSERT OR REPLACE INTO receptors
                (name,full_name,family,expression_profile,specificity,suitability,
                 internalization,notes) VALUES (?,?,?,?,?,?,?,?)""",
                (
                    r["name"], r["full_name"], r["family"], r["expression_profile"],
                    r["specificity"], r["suitability"], r["internalization"],
                    r["notes"],
                ),
            )

        # --- cancers / subtypes / targets -------------------------------
        for c in seed_data.CANCERS:
            self.conn.execute(
                "INSERT OR IGNORE INTO cancers(name) VALUES(?)", (c["name"],)
            )
            cid = self.conn.execute(
                "SELECT id FROM cancers WHERE name=?", (c["name"],)
            ).fetchone()["id"]
            for st in c["subtypes"]:
                self.conn.execute(
                    "INSERT OR IGNORE INTO cancer_subtypes(cancer_id,name,description)"
                    " VALUES(?,?,?)",
                    (cid, st["name"], st.get("description")),
                )
                stid = self.conn.execute(
                    "SELECT id FROM cancer_subtypes WHERE cancer_id=? AND name=?",
                    (cid, st["name"]),
                ).fetchone()["id"]
                for t in st["targets"]:
                    rid_row = self.conn.execute(
                        "SELECT id FROM receptors WHERE name=?", (t["receptor"],)
                    ).fetchone()
                    if rid_row is None:
                        problems.append(f"unknown receptor {t['receptor']}")
                        continue
                    self.conn.execute(
                        """INSERT OR REPLACE INTO subtype_targets
                        (subtype_id,receptor_id,motif_name,motif_sequence,mechanism,
                         optimal_length,reference_notes) VALUES (?,?,?,?,?,?,?)""",
                        (
                            stid, rid_row["id"], t.get("motif_name"),
                            t.get("motif_sequence"), t.get("mechanism"),
                            t.get("optimal_length"), t.get("reference_notes"),
                        ),
                    )

        # --- linkers ----------------------------------------------------
        for lk in seed_data.LINKERS:
            smiles = lk.get("smiles")
            if smiles is None and lk["name"].startswith("MVK"):
                try:
                    mvk = build_peptide(
                        [ResidueSpec("Met"), ResidueSpec("Val"), ResidueSpec("Lys")],
                        rows_by_code,
                    )
                    smiles = Chem.MolToSmiles(mvk)
                except Exception as exc:
                    problems.append(f"MVK build failed: {exc}")
                    smiles = ""
            ok, msg = validate_smiles(smiles or "")
            if not ok:
                problems.append(f"linker {lk['name']}: {msg}")
            mw, logp = _props_from_smiles(smiles) if ok and smiles else (0.0, 0.0)
            self.conn.execute(
                """INSERT OR REPLACE INTO linkers
                (name,smiles,linker_class,spacer_length,pk_role,application,
                 logp,mw,notes) VALUES (?,?,?,?,?,?,?,?,?)""",
                (
                    lk["name"], smiles, lk["linker_class"], lk["spacer_length"],
                    lk["pk_role"], lk["application"], logp, mw, lk["notes"],
                ),
            )

        # --- chelators ---------------------------------------------------
        for ch in seed_data.CHELATORS:
            ok, msg = validate_smiles(ch.get("smiles") or "")
            if not ok:
                problems.append(f"chelator {ch['name']}: {msg}")
            mw, logp = _props_from_smiles(ch["smiles"]) if ok and ch.get("smiles") else (0.0, 0.0)
            self.conn.execute(
                """INSERT OR REPLACE INTO chelators
                (name,smiles,denticity,isotopes,labeling,application,logp,mw,notes)
                 VALUES (?,?,?,?,?,?,?,?,?)""",
                (
                    ch["name"], ch.get("smiles"), ch["denticity"], ch["isotopes"],
                    ch["labeling"], ch["application"], logp, mw, ch["notes"],
                ),
            )

        # --- small molecules ---------------------------------------------
        for sm in seed_data.SMALL_MOLECULES:
            ok, msg = validate_smiles(sm.get("smiles") or "")
            if not ok:
                problems.append(f"small molecule {sm['name']}: {msg}")
            mw, logp = _props_from_smiles(sm["smiles"]) if ok and sm.get("smiles") else (0.0, 0.0)
            self.conn.execute(
                """INSERT OR REPLACE INTO small_molecules
                (name,smiles,category,target,logp,mw,notes) VALUES (?,?,?,?,?,?,?)""",
                (
                    sm["name"], sm.get("smiles"), sm["category"], sm["target"],
                    logp, mw, sm["notes"],
                ),
            )

        if problems:
            raise ValueError(
                "Seed validation failed:\n- " + "\n- ".join(problems)
            )
        self._commit()

    # -- generic CRUD -----------------------------------------------------
    def count(self, table: str) -> int:
        """Row count for a logical table (incl. the flattened cancers view)."""
        if table == "cancers":
            return len(self.list_rows("cancers"))
        cur = self.conn.execute(f"SELECT COUNT(*) FROM {table}")
        return int(cur.fetchone()[0])

    def list_rows(self, table: str, search: str = "") -> list[dict]:
        meta = TABLES[table]
        if table == "cancers":
            q = """
            SELECT t.id AS id, c.name AS cancer, s.name AS subtype,
                   r.name AS receptor, t.motif_name, t.motif_sequence, t.motif_smiles,
                   t.mechanism, t.optimal_length, t.reference_notes,
                   s.description AS description
            FROM subtype_targets t
            JOIN cancer_subtypes s ON s.id = t.subtype_id
            JOIN cancers c ON c.id = s.cancer_id
            JOIN receptors r ON r.id = t.receptor_id
            """
            where, params = "", []
            if search:
                like = f"%{search}%"
                where = (" WHERE c.name LIKE ? OR s.name LIKE ? OR r.name LIKE ?"
                         " OR t.motif_name LIKE ? OR t.motif_sequence LIKE ?")
                params = [like] * 5
            q += where + " ORDER BY c.name, s.name, r.name"
            return [dict(r) for r in self.conn.execute(q, params)]
        cols = ", ".join(c[0] for c in meta["columns"])
        q = f"SELECT id, {cols} FROM {table}"
        params: list[Any] = []
        if search:
            like = f"%{search}%"
            q += " WHERE " + " OR ".join(f"{c} LIKE ?" for c in meta["search_cols"])
            params = [like] * len(meta["search_cols"])
        q += " ORDER BY " + ("name" if table != "cancers" else "id")
        return [dict(r) for r in self.conn.execute(q, params)]

    def get_row(self, table: str, row_id: int) -> dict | None:
        if table == "cancers":
            rows = self.list_rows("cancers")
            return next((r for r in rows if r["id"] == row_id), None)
        cur = self.conn.execute(f"SELECT * FROM {table} WHERE id=?", (row_id,))
        row = cur.fetchone()
        return dict(row) if row else None

    def insert(self, table: str, data: dict) -> int:
        if table == "cancers":
            return self._insert_target(data)
        allowed = [c[0] for c in TABLES[table]["columns"]]
        extra = [k for k in data if k not in allowed and k != "id"]
        # keep only known columns + a few full-table fields
        full_fields = {
            "amino_acids": ["backbone_kind", "sidechain", "ca_tag", "cb_tag",
                            "pka_json", "hydrophobicity_source"],
            "receptors": [],
            "linkers": [], "chelators": [], "small_molecules": [],
        }
        keep = set(allowed) | set(full_fields.get(table, []))
        data = {k: v for k, v in data.items() if k in keep}
        if table in ("linkers", "chelators", "small_molecules", "amino_acids"):
            data = self._refresh_props(table, data)
        cols = ", ".join(data)
        ph = ", ".join("?" for _ in data)
        cur = self.conn.execute(
            f"INSERT INTO {table} ({cols}) VALUES ({ph})", list(data.values())
        )
        self._commit()
        return int(cur.lastrowid)

    def update(self, table: str, row_id: int, data: dict) -> None:
        if table == "cancers":
            self._update_target(row_id, data)
            return
        allowed = {c[0] for c in TABLES[table]["columns"]} | {
            "pka_json", "hydrophobicity_source", "backbone_kind", "sidechain",
            "ca_tag", "cb_tag",
        }
        data = {k: v for k, v in data.items() if k in allowed and k != "id"}
        if table in ("linkers", "chelators", "small_molecules", "amino_acids"):
            data = self._refresh_props(table, data, existing_id=row_id)
        if not data:
            return
        sets = ", ".join(f"{k}=?" for k in data)
        self.conn.execute(
            f"UPDATE {table} SET {sets} WHERE id=?", list(data.values()) + [row_id]
        )
        self._commit()

    def delete(self, table: str, row_id: int) -> None:
        if table == "cancers":
            self.conn.execute("DELETE FROM subtype_targets WHERE id=?", (row_id,))
            # cascade-clean empty subtypes/cancers
            self.conn.execute(
                """DELETE FROM cancer_subtypes WHERE id NOT IN
                   (SELECT DISTINCT subtype_id FROM subtype_targets)"""
            )
            self.conn.execute(
                """DELETE FROM cancers WHERE id NOT IN
                   (SELECT DISTINCT cancer_id FROM cancer_subtypes)"""
            )
        else:
            self.conn.execute(f"DELETE FROM {table} WHERE id=?", (row_id,))
        self._commit()

    def _refresh_props(self, table: str, data: dict, existing_id: int | None = None) -> dict:
        """Validate SMILES and recompute MW/cLogP on write."""
        if "smiles" in data:
            ok, msg = validate_smiles(data.get("smiles") or "")
            if not ok:
                raise ValueError(msg)
            smiles = data.get("smiles") or ""
            if smiles:
                mw, logp = _props_from_smiles(smiles)
                data["mw"] = mw
                if table != "amino_acids": data["logp"] = logp
            else:
                data["mw"] = None
                if table != "amino_acids": data["logp"] = None
        if table == "amino_acids" and "smiles" in data:
            ok, _ = validate_smiles(data.get("smiles") or "")
            if ok and data.get("smiles"):
                mw, _ = _props_from_smiles(data["smiles"])
                data["mw"] = mw
            # charge from pka_json if provided
            if data.get("pka_json"):
                try:
                    pka = json.loads(data["pka_json"])
                    data["charge_ph74"] = round(_charge_from_pka(pka), 3)
                except json.JSONDecodeError:
                    pass
        return data

    def _insert_target(self, data: dict) -> int:
        """Create cancer/subtype/receptor/target row (flattened UI model)."""
        if data.get('motif_smiles'):
            ok, error = validate_smiles(data['motif_smiles'])
            if not ok: raise ValueError('Invalid motif SMILES: '+error)
        cancer = data.get("cancer") or ""
        subtype = data.get("subtype") or ""
        receptor = data.get("receptor") or ""
        if not (cancer and subtype and receptor):
            raise ValueError("cancer, subtype and receptor are required")
        self.conn.execute("INSERT OR IGNORE INTO cancers(name) VALUES(?)", (cancer,))
        cid = self.conn.execute(
            "SELECT id FROM cancers WHERE name=?", (cancer,)
        ).fetchone()["id"]
        self.conn.execute(
            "INSERT OR IGNORE INTO cancer_subtypes(cancer_id,name,description)"
            " VALUES(?,?,?)",
            (cid, subtype, data.get("description")),
        )
        stid = self.conn.execute(
            "SELECT id FROM cancer_subtypes WHERE cancer_id=? AND name=?",
            (cid, subtype),
        ).fetchone()["id"]
        rid_row = self.conn.execute(
            "SELECT id FROM receptors WHERE name=?", (receptor,)
        ).fetchone()
        if rid_row is None:
            raise ValueError(
                f"receptor '{receptor}' does not exist - add it in the "
                "Receptors database first"
            )
        cur = self.conn.execute(
            """INSERT INTO subtype_targets
            (subtype_id,receptor_id,motif_name,motif_sequence,motif_smiles,mechanism,
             optimal_length,reference_notes) VALUES (?,?,?,?,?,?,?,?)""",
            (
                stid, rid_row["id"], data.get("motif_name"),
                data.get("motif_sequence"), data.get("motif_smiles"), data.get("mechanism"),
                data.get("optimal_length"), data.get("reference_notes"),
            ),
        )
        self._commit()
        return int(cur.lastrowid)

    def _update_target(self, row_id: int, data: dict) -> None:
        fields = {
            k: data[k]
            for k in ("motif_name", "motif_sequence", "motif_smiles", "mechanism",
                      "optimal_length", "reference_notes")
            if k in data
        }
        if data.get('motif_smiles'):
            ok, error = validate_smiles(data['motif_smiles'])
            if not ok: raise ValueError('Invalid motif SMILES: '+error)
        # Preserve the old row if moving a target fails validation or insertion.
        if "cancer" in data or "subtype" in data or "receptor" in data:
            existing = self.get_row('cancers', row_id)
            if not existing: raise ValueError('Record not found.')
            merged = {**existing, **data}
            prior_batch = self._batch
            self._batch = True
            try:
                self.delete('cancers', row_id)
                self._insert_target(merged)
                if not prior_batch: self.conn.commit()
            except Exception:
                if not prior_batch: self.conn.rollback()
                raise
            finally:
                self._batch = prior_batch
            return
        if fields:
            sets = ", ".join(f"{k}=?" for k in fields)
            self.conn.execute(
                f"UPDATE subtype_targets SET {sets} WHERE id=?",
                list(fields.values()) + [row_id],
            )
            self._commit()

    # -- import / export ---------------------------------------------------
    def export_rows(self, table: str) -> list[dict]:
        return self.list_rows(table)

    def export_csv(self, table: str) -> str:
        rows = self.export_rows(table)
        if not rows:
            return ""
        buf = io.StringIO()
        writer = csv.DictWriter(buf, fieldnames=list(rows[0].keys()),
                                extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
        return buf.getvalue()

    def export_json(self, table: str) -> str:
        return json.dumps(self.export_rows(table), ensure_ascii=False, indent=2)

    def import_rows(self, table: str, rows: list[dict]) -> int:
        count = 0
        for row in rows:
            try:
                if table == "cancers":
                    self._insert_target(row)
                else:
                    self.insert(table, row)
                count += 1
            except (ValueError, sqlite3.IntegrityError):
                continue
        return count

    # -- engine query helpers ----------------------------------------------
    def amino_acid_map(self) -> dict[str, dict]:
        rows = [dict(r) for r in self.conn.execute("SELECT * FROM amino_acids")]
        return {r["code3"]: r for r in rows}

    def list_cancers(self) -> list[str]:
        return [r["name"] for r in self.conn.execute("SELECT name FROM cancers ORDER BY name")]

    def list_subtypes(self, cancer: str) -> list[dict]:
        return [
            dict(r)
            for r in self.conn.execute(
                """SELECT s.id, s.name, s.description FROM cancer_subtypes s
                   JOIN cancers c ON c.id=s.cancer_id WHERE c.name=? ORDER BY s.name""",
                (cancer,),
            )
        ]

    def targets_for(self, cancer: str, subtype: str) -> list[dict]:
        return [
            dict(r)
            for r in self.conn.execute(
                """
                SELECT t.id AS target_id, r.name AS receptor, r.full_name,
                       r.family, r.expression_profile, r.specificity,
                       r.suitability, r.internalization,
                       r.notes AS receptor_notes,
                       t.motif_name, t.motif_sequence, t.motif_smiles, t.mechanism,
                       t.optimal_length, t.reference_notes
                FROM subtype_targets t
                JOIN cancer_subtypes s ON s.id=t.subtype_id
                JOIN cancers c ON c.id=s.cancer_id
                JOIN receptors r ON r.id=t.receptor_id
                WHERE c.name=? AND s.name=?
                ORDER BY r.specificity DESC
                """,
                (cancer, subtype),
            )
        ]

    def linkers_where(self, pk_role: str | None = None,
                      application: str | None = None) -> list[dict]:
        q = "SELECT * FROM linkers"
        conds, params = [], []
        if pk_role:
            conds.append("pk_role=?")
            params.append(pk_role)
        if application:
            conds.append("(application=? OR application='Theranostic')")
            params.append(application)
        if conds:
            q += " WHERE " + " AND ".join(conds)
        return [dict(r) for r in self.conn.execute(q, params)]

    def chelators_for(self, isotope: str | None = None,
                      application: str | None = None) -> list[dict]:
        q = "SELECT * FROM chelators"
        conds, params = [], []
        if isotope:
            conds.append("isotopes LIKE ?")
            params.append(f"%{isotope}%")
        if application:
            conds.append("(application=? OR application='Theranostic')")
            params.append(application)
        if conds:
            q += " WHERE " + " AND ".join(conds)
        rows = [dict(r) for r in self.conn.execute(q, params)]
        if isotope and not rows:
            rows = [dict(r) for r in self.conn.execute("SELECT * FROM chelators")]
        return rows

    def close(self) -> None:
        self.conn.close()
