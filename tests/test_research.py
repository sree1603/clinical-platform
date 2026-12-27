import duckdb

from src.clean import clean
from src.ingest import ingest
from src.research import research, safe_steps

# id: (birth, diagnosis code, HbA1c date, HbA1c value). Metformin starts 2000-06-15.
PEOPLE = {
    "counted":    ("1982-06-15", "44054006", "2000-06-16", "5.8"),  # 18 that very day
    "too_young":  ("1982-06-16", "44054006", "2000-06-16", "5.8"),
    "same_day":   ("1970-01-01", "44054006", "2000-06-15", "9.0"),
    "not_above":  ("1970-01-01", "44054006", "2001-01-01", "5.7"),
    "prediabetes": ("1970-01-01", "714628002", "2001-01-01", "9.0"),
}


def test_every_boundary_of_the_question(tmp_path):
    files = {
        "patients": ["Id,BIRTHDATE,DEATHDATE"],
        "conditions": ["START,STOP,PATIENT,CODE,DESCRIPTION"],
        "medications": ["START,STOP,PATIENT,CODE,DESCRIPTION"],
        "observations": ["DATE,PATIENT,CODE,DESCRIPTION,VALUE,UNITS,TYPE"],
    }
    for pid, (birth, code, day, value) in PEOPLE.items():
        files["patients"].append(f"{pid},{birth},")
        files["conditions"].append(f"2010-01-01,,{pid},{code},x")
        for start in ("2000-06-15", "2005-01-01"):  # two rows: counted once
            files["medications"].append(f"{start}T23:00:00Z,,{pid},860975,Metformin 500 MG")
        files["observations"].append(f"{day}T01:00:00Z,{pid},4548-4,HbA1c,{value},%,numeric")
    for name, lines in files.items():
        (tmp_path / f"{name}.csv").write_text("\n".join(lines) + "\n", encoding="utf-8")
    con = duckdb.connect()
    ingest(tmp_path, con, tmp_path)
    clean(con)
    assert research(con) == [4, 4, 3, 1]


def test_small_groups_are_hidden():
    assert safe_steps([382, 300, 300, 200]) == [382, 300, 300, 200]
    assert safe_steps([382, 205, 204, 200]) == [382, None, None, 200]
    assert safe_steps([12, 9, 9, 3]) == [12, None, None, None]
