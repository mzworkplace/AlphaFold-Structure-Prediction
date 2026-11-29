"""Database: seeding, idempotency, CRUD and engine queries."""

from __future__ import annotations

from drugdesign.db import Database


def test_seed_counts(db):
    assert db.count("amino_acids") >= 40
    assert db.count("receptors") >= 15
    assert db.count("cancers") >= 10
    assert db.count("linkers") >= 15
    assert db.count("chelators") >= 8
    assert db.count("small_molecules") >= 3


def test_seed_idempotent(tmp_path):
    path = tmp_path / "idem.db"
    d1 = Database(str(path))
    n = d1.count("amino_acids")
    d1.close()
    d2 = Database(str(path))          # re-open must not duplicate
    assert d2.count("amino_acids") == n
    d2.close()


def test_cancers_flattened_view(db):
    rows = db.list_rows("cancers", search="TNBC")
    assert rows, "TNBC rows expected"
    row = rows[0]
    for key in ("cancer", "subtype", "receptor", "motif_name"):
        assert key in row


def test_targets_for_breast_tnbc(db):
    rows = db.targets_for("Breast Cancer", "Triple-Negative (TNBC)")
    assert len(rows) >= 4
    receptors = {r["receptor"] for r in rows}
    assert "CXCR4" in receptors
    assert any(r.get("motif_sequence") for r in rows)


def test_crud_small_molecule(tmp_path, db):
    rid = db.insert("small_molecules", {
        "name": "PYTEST-MOL", "smiles": "CCO",
        "category": "test", "target": "none", "notes": "n1"})
    rows = db.list_rows("small_molecules", search="PYTEST-MOL")
    assert len(rows) == 1
    db.update("small_molecules", rid, {"notes": "n2"})
    rows = db.list_rows("small_molecules", search="PYTEST-MOL")
    assert rows[0]["notes"] == "n2"
    db.delete("small_molecules", rid)
    assert not db.list_rows("small_molecules", search="PYTEST-MOL")


def test_props_refresh_on_insert(db):
    rid = db.insert("small_molecules", {
        "name": "PYTEST-ASP", "smiles": "CC(=O)Oc1ccccc1C(=O)O",
        "category": "test", "target": "none", "notes": ""})
    row = db.get_row("small_molecules", rid)
    assert row and abs(float(row["mw"]) - 180.16) < 0.5
    db.delete("small_molecules", rid)


def test_import_export_roundtrip(tmp_path, db):
    csv_text = db.export_csv("linkers")
    assert "name" in csv_text.splitlines()[0]
    payload = db.export_json("chelators")
    assert payload.strip().startswith("[")


def test_assistant_batch_rollback(db):
    import pytest
    before=db.count('small_molecules')
    rows=[{'name':'BATCH-ROLLBACK','smiles':'CCO','notes':'TEST fixture'},
          {'name':'BATCH-ROLLBACK','smiles':'CCN','notes':'TEST fixture duplicate'}]
    with pytest.raises(Exception):db.insert_batch('small_molecules',rows)
    assert db.count('small_molecules')==before


def test_assistant_batch_validation(db):
    import pytest
    with pytest.raises(ValueError):db.insert_batch('small_molecules',[{'name':'BAD','smiles':'invalid','notes':'test'}])
    with pytest.raises(ValueError):db.insert_batch('small_molecules',[{'name':'BAD','smiles':'CCO','notes':'test','sql':'DROP TABLE'}])
