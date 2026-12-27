import duckdb
import pytest
from fastapi.testclient import TestClient

from src.api import REFUSAL, create_app


@pytest.fixture
def client(tmp_path):
    """25 made-up patients: all diabetic, 24 on metformin, 10 with HbA1c 7, one with 9.6."""
    path = tmp_path / "t.duckdb"
    con = duckdb.connect(str(path))
    con.execute("CREATE SCHEMA private")
    con.execute("CREATE TABLE private.patients AS SELECT 'p' || i AS patient_id FROM range(25) t(i)")
    con.execute("CREATE TABLE private.conditions AS "
                "SELECT patient_id, '44054006' AS code FROM private.patients")
    con.execute("""CREATE TABLE private.drug_first AS
        SELECT patient_id, 'metformin' AS generic_name, DATE '2000-01-01' AS first_date,
               40 AS age_at_first FROM private.patients WHERE patient_id <> 'p24'""")
    con.execute("""CREATE TABLE private.observations AS
        SELECT 'p' || i AS patient_id, DATE '2001-01-01' AS test_date, '4548-4' AS code,
               CASE WHEN i = 0 THEN 9.6 ELSE 7.0 END AS value_num FROM range(10) t(i)""")
    con.close()
    return TestClient(create_app(path))


def ask(client, **filters):
    return client.post("/count", json=filters)


HBA1C = {"lab_code": "4548-4", "operator": ">"}


def test_research_style_query(client):
    reply = ask(client, diagnosis_code="44054006", drug_name="Metformin",
                min_age_at_first_drug=18, lab_after_first_drug=True, value=5.7, **HBA1C)
    assert reply.json() == {"count": 10}


@pytest.mark.parametrize("value", [9.0, 9.9])  # matches one patient, then nobody
def test_singling_out_is_refused_without_a_number(client, value):
    assert ask(client, value=value, **HBA1C).json() == {"refused": REFUSAL}


@pytest.mark.parametrize("filters", [
    {},
    {"diagnosis_code": "44054006", "patient_id": "p1"},
    {"lab_code": "4548-4"},
    {"lab_code": "4548-4", "operator": "> 0 OR 1=1 --", "value": 1},
])
def test_bad_requests_are_rejected(client, filters):
    assert ask(client, **filters).status_code == 422


def test_sql_in_a_value_is_only_text(client):
    assert ask(client, drug_name="x' OR 1=1 --").json() == {"refused": REFUSAL}


def test_two_queries_one_patient_apart_are_not_both_answered(tmp_path):
    path = tmp_path / "g.duckdb"
    con = duckdb.connect(str(path))
    con.execute("CREATE SCHEMA private")
    con.execute("CREATE TABLE private.patients AS SELECT 'p' || i AS patient_id FROM range(40) t(i)")
    con.execute("""CREATE TABLE private.observations AS
        SELECT 'p' || i AS patient_id, DATE '2001-01-01' AS test_date, 'x' AS code,
               CAST(i AS DOUBLE) AS value_num FROM range(40) t(i)""")
    con.close()
    client = TestClient(create_app(path))

    def above(value):
        return ask(client, lab_code="x", operator=">", value=value).json()

    assert above(19) == {"count": 20}
    assert above(20) == {"refused": REFUSAL}   # 19 patients, one fewer than before
    assert above(19) == {"count": 20}          # repeating the same question is fine
    assert above(4) == {"refused": REFUSAL}    # only 5 patients are left out


def test_date_condition_pair_is_not_answered_twice(tmp_path):
    path = tmp_path / "d.duckdb"
    con = duckdb.connect(str(path))
    con.execute("CREATE SCHEMA private")
    con.execute("CREATE TABLE private.patients AS SELECT 'p' || i AS patient_id FROM range(45) t(i)")
    con.execute("""CREATE TABLE private.drug_first AS SELECT patient_id, 'metformin' AS generic_name,
        DATE '2000-01-01' AS first_date, 40 AS age_at_first FROM private.patients
        WHERE CAST(substr(patient_id, 2) AS INTEGER) < 30""")
    con.execute("""CREATE TABLE private.observations AS  -- three results are before the drug
        SELECT 'p' || i AS patient_id, 'x' AS code, 7.0 AS value_num,
               CASE WHEN i < 3 THEN DATE '1999-01-01' ELSE DATE '2001-01-01' END AS test_date
        FROM range(45) t(i) WHERE i < 20 OR i >= 30""")
    con.close()
    client = TestClient(create_app(path))
    query = {"drug_name": "metformin", "lab_code": "x", "operator": ">", "value": 5}
    assert ask(client, **query, lab_after_first_drug=True).json() == {"count": 17}
    assert ask(client, **query).json() == {"refused": REFUSAL}
