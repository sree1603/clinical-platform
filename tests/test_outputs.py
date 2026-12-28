"""Run the real command on a different, made-up folder and search everything it writes."""
import json
import os
import subprocess
import sys
from pathlib import Path

import duckdb
from fastapi.testclient import TestClient

from src.api import create_app

ROOT = Path(__file__).resolve().parent.parent
SECRETS = ["orig-patient-1", "999-12-3456", "S9999", "X8888", "Asha12", "Rao34", "12 Hill Road"]
FILES = {
    "patients": ["Id,BIRTHDATE,DEATHDATE,SSN,DRIVERS,PASSPORT,FIRST,LAST,ADDRESS",
                 "orig-patient-1,1970-01-01,,999-12-3456,S9999,X8888,Asha12,Rao34,12 Hill Road"],
    "conditions": ["START,STOP,PATIENT,CODE,DESCRIPTION", ",,orig-patient-1,1,x"],
    "medications": ["START,STOP,PATIENT,CODE,DESCRIPTION",   # no metformin with this code
                    "2001-01-01T00:00:00Z,,orig-patient-1,1,Glucophage-XR Metformin 750 MG"],
    "observations": ["DATE,PATIENT,CODE,DESCRIPTION,VALUE,UNITS,TYPE",
                     "2002-01-01T00:00:00Z,orig-patient-1,4548-4,HbA1c,43,mmol/mol,numeric",
                     "2002-01-02T00:00:00Z,orig-patient-1,4548-4,HbA1c,6,furlong,numeric",
                     "bad,line"],
}


def test_new_folder_runs_and_no_output_identifies_anyone(tmp_path):
    for name, lines in FILES.items():
        (tmp_path / f"{name}.csv").write_text("\n".join(lines) + "\n", encoding="utf-8")
    out = tmp_path / "out"
    run = subprocess.run(
        [sys.executable, "run.py", "--data", str(tmp_path), "--out", str(out)], cwd=ROOT,
        env={**os.environ, "PSEUDONYM_KEY": "test-key-of-16-or-more"},
        capture_output=True, text=True)
    assert run.returncode == 0, run.stderr
    assert "refused" in run.stdout

    # The kept database holds private tables only, and no original value in its bytes.
    con = duckdb.connect(str(out / "clinical.duckdb"), read_only=True)
    schemas = con.execute("SELECT DISTINCT table_schema FROM information_schema.tables").fetchall()
    con.close()
    assert schemas == [("private",)]
    stored = (out / "clinical.duckdb").read_bytes()
    assert not [s for s in SECRETS if s.encode() in stored]

    client = TestClient(create_app(out / "clinical.duckdb"))
    replies = [client.post("/count", json=body).text for body in (
        {"drug_name": "metformin"},
        {"diagnosis_code": "1", "patient_id": "orig-patient-1"},
        {"diagnosis_code": "Asha12" * 20})]
    written = [p.read_text(encoding="utf-8") for p in out.iterdir() if p.suffix != ".duckdb"]
    everything = run.stdout + run.stderr + "".join(replies + written)
    assert not [s for s in SECRETS if s in everything]

    report = json.loads((out / "quality_report.json").read_text(encoding="utf-8"))
    for f in report["files"].values():
        assert f["lines_read"] == f["kept"] + f["removed"] + f["unreadable"]
    assert report["lab_codes_with_more_than_one_unit"] == 0
