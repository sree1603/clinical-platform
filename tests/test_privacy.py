import duckdb
import pytest

from src.clean import clean
from src.ingest import ingest
from src.privacy import build_private, load_key, private_research
from src.research import research

SECRETS = ["real-patient-id", "999-12-3456", "Asha12", "Rao34", "12 Hill Road", "visit-1"]
FILES = {
    "patients": ["Id,BIRTHDATE,DEATHDATE,SSN,FIRST,LAST,ADDRESS",
                 "real-patient-id,1970-02-10,,999-12-3456,Asha12,Rao34,12 Hill Road"],
    "conditions": ["START,STOP,PATIENT,ENCOUNTER,CODE,DESCRIPTION",
                   "2000-01-01,,real-patient-id,visit-1,44054006,Diabetes"],
    "medications": ["START,STOP,PATIENT,CODE,DESCRIPTION",
                    "2001-01-01T00:00:00Z,,real-patient-id,860975,Metformin 500 MG"],
    "observations": ["DATE,PATIENT,CODE,DESCRIPTION,VALUE,UNITS,TYPE",
                     "2001-03-01T00:00:00Z,real-patient-id,4548-4,HbA1c,7.0,%,numeric",
                     "2001-03-01T00:00:00Z,real-patient-id,1,Note,Asha12,,text"],
}


@pytest.fixture
def con(tmp_path):
    for name, lines in FILES.items():
        (tmp_path / f"{name}.csv").write_text("\n".join(lines) + "\n", encoding="utf-8")
    database = duckdb.connect()
    ingest(tmp_path, database, tmp_path)
    clean(database)
    build_private(database, b"a-test-key-of-16+")
    return database


def everything(con):
    names = [r[0] for r in con.execute("SELECT table_name FROM information_schema.tables "
                                       "WHERE table_schema = 'private'").fetchall()]
    return str([con.execute(f"SELECT * FROM private.{n} ORDER BY ALL").fetchall() for n in names])


def test_no_original_identifier_reaches_private_tables(con):
    text = everything(con)
    assert not [s for s in SECRETS if s in text]


def test_dates_move_together_and_answer_is_unchanged(con):
    gaps = con.execute("""SELECT o.test_date - m.start_date, m.start_date - p.birth_date,
        m.start_date <> DATE '2001-01-01'
        FROM private.patients p JOIN private.medications m USING (patient_id)
        JOIN private.observations o USING (patient_id)""").fetchone()
    assert gaps == (59, 11283, True)
    assert private_research(con) == research(con) == [1, 1, 1, 1]


def test_same_key_same_ids_other_key_other_ids(con):
    first = everything(con)
    build_private(con, b"a-test-key-of-16+")
    assert everything(con) == first
    build_private(con, b"another-key-of-16+")
    assert everything(con) != first


def test_key_is_created_once(tmp_path, monkeypatch):
    monkeypatch.delenv("PSEUDONYM_KEY", raising=False)
    assert load_key(tmp_path / "p.key") == load_key(tmp_path / "p.key")
