import duckdb
import pytest

from src.ingest import IngestError, ingest

FILES = {
    "patients": "Id,BIRTHDATE,DEATHDATE\np1,1980-01-01,\n",
    "conditions": "START,STOP,PATIENT,CODE,DESCRIPTION\n2000-01-01,,p1,44054006,Diabetes\n",
    "medications": "START,STOP,PATIENT,CODE,DESCRIPTION\n2001-01-01T00:00:00Z,,p1,860975,metformin\n",
    "observations": "DATE,PATIENT,CODE,DESCRIPTION,VALUE,UNITS,TYPE\n"
                    '2002-01-01T00:00:00Z,p1,4548-4,"HbA1c, blood",6.1,%,numeric\n',
}


@pytest.fixture
def data_dir(tmp_path):
    folder = tmp_path / "data"
    folder.mkdir()
    for name, text in FILES.items():
        (folder / f"{name}.csv").write_text(text, encoding="utf-8")
    return folder


def test_loads_text_and_keeps_line_numbers(data_dir, tmp_path):
    con = duckdb.connect()
    ingest(data_dir, con, tmp_path)
    row = con.execute("SELECT _line, CODE, DESCRIPTION, VALUE FROM raw.observations").fetchone()
    assert row == ("2", "4548-4", "HbA1c, blood", "6.1")


def test_bad_lines_are_logged_not_dropped(data_dir, tmp_path):
    with open(data_dir / "conditions.csv", "a", encoding="utf-8") as f:
        f.write('too,few\n2000-01-01,,p1,"unclosed,Diabetes\n')
    con = duckdb.connect()
    report = ingest(data_dir, con, tmp_path)
    assert report["conditions"] == (3, 1, 2)
    lines = con.execute("SELECT line_no FROM clean.rejected_rows ORDER BY 1").fetchall()
    assert lines == [(3,), (4,)]


def test_missing_column_stops(data_dir, tmp_path):
    (data_dir / "patients.csv").write_text("Id,BIRTHDATE\np1,1980-01-01\n", encoding="utf-8")
    with pytest.raises(IngestError, match="DEATHDATE"):
        ingest(data_dir, duckdb.connect(), tmp_path)
