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

RESEARCH = {"diagnosis_code": "44054006", "drug_name": "metformin", "min_age_at_first_drug": 18,
            "lab_code": "4548-4", "operator": ">", "value": 5.7, "lab_after_first_drug": True}
HBA1C = "2005-01-01T00:00:00Z,{},4548-4,HbA1c,{},{},numeric"
BAD_ROWS = [  # (what we try, the line added to observations.csv)
    ("HbA1c in an unknown unit (mg/dL)", HBA1C.format("p1", 43, "mg/dL")),
    ("HbA1c of 43 wrongly marked %", HBA1C.format("p1", 43, "%")),
    ("impossible date, 30 February", HBA1C.format("p1", 6.0, "%").replace("01-01T", "02-30T")),
    ("result for an unknown patient", HBA1C.format("nobody", 6.0, "%")),
    ("line with broken quoting", '2005-01-01T00:00:00Z,p1,"4548-4,HbA1c,6.0,%,numeric'),
]


def write_files(folder):
    """12 made-up diabetic patients; only the first has a very high HbA1c."""
    ids = [f"p{i}" for i in range(1, 13)]
    good = [HBA1C.format(p, 9.9 if p == "p1" else 7.0, "%") for p in ids]
    files = {
        "patients": ["Id,BIRTHDATE,DEATHDATE,SSN,FIRST,LAST"]
                    + [f"{p},1970-01-01,,000-00-{i:04d},Demo{i},Person{i}"
                       for i, p in enumerate(ids)],
        "conditions": ["START,STOP,PATIENT,CODE,DESCRIPTION"]
                      + [f"2000-01-01,,{p},44054006,Diabetes" for p in ids],
        "medications": ["START,STOP,PATIENT,CODE,DESCRIPTION"],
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


if __name__ == "__main__":
    main()
