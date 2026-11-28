"""Shared fixtures for DrugDesign tests."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


@pytest.fixture(scope="session")
def db(tmp_path_factory):
    """One seeded Database for the whole session."""
    from drugdesign.db import Database

    path = tmp_path_factory.mktemp("db") / "test.db"
    database = Database(str(path))
    yield database
    database.close()


@pytest.fixture(scope="session")
def design_result(db):
    """The acceptance design query result, computed once."""
    from drugdesign.engine import DesignEngine, DesignRequest

    eng = DesignEngine(db)
    req = DesignRequest(
        cancer="Breast Cancer", subtype="Triple-Negative (TNBC)",
        application="Theranostic", construct="Peptide + Linker + Chelator",
        mechanism="Antagonist", stability="High Metabolic Stability",
        half_life="Long Half-Life", length=None, n_candidates=10,
    )
    return eng.design(req)
