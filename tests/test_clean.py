import duckdb
import pytest

from src.clean import clean
from src.drugs import generic_name
from src.ingest import ingest

FILES = {
    "patients": ["Id,BIRTHDATE,DEATHDATE", "p1,1980-01-01,"],
    "conditions": ["START,STOP,PATIENT,CODE,DESCRIPTION", "2000-01-01,,p1,44054006,Diabetes"],
    "medications": ["START,STOP,PATIENT,CODE,DESCRIPTION",
                    "2001-05-01T10:00:00Z,2000-01-01T10:00:00Z,p1,860975,"
                    "24 HR Metformin hydrochloride 500 MG Extended Release Oral Tablet"],
    "observations": ["DATE,PATIENT,CODE,DESCRIPTION,VALUE,UNITS,TYPE",
                     "2002-01-01T00:00:00Z,p1,4548-4,HbA1c,6.1,%,numeric",
                     "2002-01-01T00:00:00Z,p1,4548-4,HbA1c,6.1,%,numeric",      # duplicate
                     "2002-02-01T00:00:00Z,p1,4548-4,HbA1c,43,mg/dL,numeric",  # wrong unit
                     "2002-02-30T00:00:00Z,p1,4548-4,HbA1c,6.0,%,numeric",      # impossible
                     "1970-01-01T00:00:00Z,p1,4548-4,HbA1c,6.0,%,numeric",      # before birth
                     "2002-03-01T00:00:00Z,nobody,4548-4,HbA1c,6.0,%,numeric",  # unknown
                     "2002-04-01T00:00:00Z,p1,4548-4,HbA1c,43,%,numeric",       # wrong scale
                     "2002-01-01T00:00:00Z,p1,10834-0,Globulin,2.7,g/L,numeric",   # mislabelled
                     "2002-01-01T00:00:00Z,p1,10834-0,Globulin,27,g/L,numeric"],  # true g/L
}


@pytest.fixture
def con(tmp_path):
    for name, lines in FILES.items():
        (tmp_path / f"{name}.csv").write_text("\n".join(lines) + "\n", encoding="utf-8")
    database = duckdb.connect()
    ingest(tmp_path, database, tmp_path)
    clean(database)
    return database


def test_bad_observations_are_removed_with_a_reason(con):
    rows = con.execute("SELECT line_no, reason FROM clean.rejected_rows ORDER BY 1").fetchall()
    assert rows == [(3, "exact duplicate"), (4, "unrecognised unit for this test"),
                    (5, "missing or unreadable DATE"), (6, "DATE before birth"),
                    (7, "unknown or rejected patient"),
                    (8, "value outside the plausible range"),
                    (10, "value outside the plausible range")]


def test_bad_stop_keeps_the_metformin_start(con):
    row = con.execute("SELECT CAST(START AS VARCHAR), STOP, generic_name "
                      "FROM clean.medications").fetchone()
    assert row == ("2001-05-01", None, "metformin")


@pytest.mark.parametrize("description, expected", [
    ("Vitamin B 12 5 MG/ML Injectable Solution", "vitamin b 12"),
    ("lisinopril 10 MG Oral Tablet", "lisinopril"),
    ("Acetaminophen 325 MG / HYDROcodone Bitartrate 7.5 MG Oral Tablet",
     "acetaminophen / hydrocodone"),
    ("NDA020503 200 ACTUAT Albuterol 0.09 MG/ACTUAT Metered Dose Inhaler", "albuterol"),
    ("1 ML DOCEtaxel 20 MG/ML Injection", "docetaxel"),
])
def test_generic_names(description, expected):
    assert generic_name(description) == expected


def test_mislabelled_unit_is_standardised(con):
    row = con.execute("SELECT UNITS, value_num FROM clean.observations "
                      "WHERE CODE = '10834-0'").fetchone()
    assert row == ("g/dL", 2.7)


def test_hba1c_in_mmol_per_mol_is_converted(tmp_path):
    files = dict(FILES, observations=[FILES["observations"][0],
                 "2002-01-01T00:00:00Z,p1,4548-4,HbA1c,43,mmol/mol,numeric"])
    for name, lines in files.items():
        (tmp_path / f"{name}.csv").write_text("\n".join(lines) + "\n", encoding="utf-8")
    database = duckdb.connect()
    ingest(tmp_path, database, tmp_path)
    clean(database)
    value, unit = database.execute("SELECT value_num, UNITS FROM clean.observations").fetchone()
    assert (round(value, 2), unit) == (6.09, "%")


@pytest.mark.parametrize("description", [
    "Fortamet 500 MG Extended Release Oral Tablet [Metformin]",
    "Glucophage 850 MG Oral Tablet", "metformin XR", "Glucophage-XR Metformin 750 MG"])
def test_unusual_metformin_names(description):
    assert generic_name(description) == "metformin"
