"""Demo: the research answer, then deliberately bad inputs. Run: python demo.py

The bad inputs are made-up files in a temporary folder. Your data is not touched.
"""
import secrets
import tempfile
from pathlib import Path

import duckdb
from fastapi.testclient import TestClient

from src.api import create_app
from src.clean import clean
from src.ingest import ingest
from src.privacy import build_private
from src.research import DIAGNOSIS, DRUG, LAB, MIN_AGE, THRESHOLD

RESEARCH = {"diagnosis_code": DIAGNOSIS, "drug_name": DRUG, "min_age_at_first_drug": MIN_AGE,
            "lab_code": LAB, "operator": ">", "value": THRESHOLD, "lab_after_first_drug": True}
HBA1C = "2005-01-01T00:00:00Z,{},4548-4,HbA1c,{},{},numeric"
BAD_ROWS = [  # (what we try, the line added to observations.csv)
    ("HbA1c in an unknown unit (mg/dL)", HBA1C.format("p1", 43, "mg/dL")),
    ("HbA1c of 43 wrongly marked %", HBA1C.format("p1", 43, "%")),
    ("impossible date, 30 February", HBA1C.format("p1", 6.0, "%").replace("01-01T", "02-30T")),
    ("result for an unknown patient", HBA1C.format("nobody", 6.0, "%")),
    ("line with broken quoting", '2005-01-01T00:00:00Z,p1,"4548-4,HbA1c,6.0,%,numeric'),
]


def write_files(folder):
    """37 made-up diabetic patients, built so that two queries differ by two people."""
    ids = [f"p{i}" for i in range(1, 38)]
    on_drug = ids[:27]  # 13 high after the drug, 2 high only before it, 12 never high
    good = []
    for i, p in enumerate(ids):
        value = 9.9 if i == 0 else 5.0 if 15 <= i < 27 else 7.0
        line = HBA1C.format(p, value, "%")
        good.append(line.replace("2005-", "1999-") if i in (13, 14) else line)
    files = {
        "patients": ["Id,BIRTHDATE,DEATHDATE,SSN,FIRST,LAST"]
                    + [f"{p},1970-01-01,,000-00-{i:04d},Demo{i},Person{i}"
                       for i, p in enumerate(ids)],
        "conditions": ["START,STOP,PATIENT,CODE,DESCRIPTION"]
                      + [f"2000-01-01,,{p},{DIAGNOSIS},Diabetes" for p in ids],
        "medications": ["START,STOP,PATIENT,CODE,DESCRIPTION"]
                       + [f"2001-01-01T00:00:00Z,,{p},860975,Metformin 500 MG" for p in on_drug],
        "observations": ["DATE,PATIENT,CODE,DESCRIPTION,VALUE,UNITS,TYPE"] + good
                        + [line for _, line in BAD_ROWS],
    }
    for name, lines in files.items():
        (folder / f"{name}.csv").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return 2 + len(good)  # file line number of the first bad row


def show(title, client, body):
    reply = client.post("/count", json=body)
    result = reply.json() if reply.status_code == 200 else f"rejected ({reply.status_code})"
    print(f"  {title:<40}{result}")


def main():
    print("1. Research question, on the data loaded by run.py")
    real = Path("output/clinical.duckdb")
    if real.exists():
        show("patients matching", TestClient(create_app(real)), RESEARCH)
    else:
        print("  Run run.py first.")

    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        first_bad = write_files(folder)
        database = folder / "demo.duckdb"
        con = duckdb.connect(str(database))
        ingest(folder, con, folder)
        clean(con)
        build_private(con, secrets.token_bytes(32))
        private = con.execute("SELECT * FROM private.patients ORDER BY patient_id LIMIT 1")
        names = [d[0] for d in private.description]
        example = dict(zip(names, private.fetchone()))
        reasons = dict(con.execute("SELECT line_no, reason FROM clean.rejected_rows").fetchall())
        con.close()

        print("\n2. A made-up patient after de-identification")
        for name, value in example.items():
            print(f"  {name:<14}{value}")

        print("\n3. Bad rows")
        for line_no, (title, _) in enumerate(BAD_ROWS, start=first_bad):
            print(f"  {title:<40}{reasons.get(line_no, 'ACCEPTED (unexpected)')}")

        print("\n4. Bad queries")
        client = TestClient(create_app(database))
        lab = {"lab_code": "4548-4", "operator": ">"}
        show("allowed: HbA1c above 5.7", client, {**lab, "value": 5.7})
        show("singles out one patient: above 9.5", client, {**lab, "value": 9.5})
        show("asks by patient_id", client, {**lab, "value": 5.7, "patient_id": "p1"})

        print("\n5. Two queries that together would reveal two people")
        pair = {**lab, "value": 5.7, "drug_name": "metformin"}
        show("high HbA1c after first metformin", client, {**pair, "lab_after_first_drug": True})
        show("same, at any time", client, pair)


if __name__ == "__main__":
    main()
