"""Independent check of the research answer: Pandas on the raw CSVs, no shared SQL.

Run after run.py:  python crosscheck.py --data <folder>
"""
import argparse
import csv
import sys
from pathlib import Path

import duckdb
import pandas as pd

from src.privacy import private_research
from src.research import DIAGNOSIS, DRUG, LAB, MIN_AGE, THRESHOLD, report_lines


def read(folder, name, columns):
    return pd.read_csv(Path(folder) / f"{name}.csv", usecols=columns, dtype=str,
                       on_bad_lines="skip")


def pandas_counts(folder):
    conditions = read(folder, "conditions", ["PATIENT", "CODE"])
    diabetes = set(conditions.loc[conditions.CODE == DIAGNOSIS, "PATIENT"])

    drugs = read(folder, "medications", ["START", "PATIENT", "DESCRIPTION"])
    with open(Path(__file__).parent / "rules" / "brands.csv", encoding="utf-8", newline="") as f:
        words = [r["word"] for r in csv.DictReader(f) if DRUG in r["generic_name"]] + [DRUG]
    drugs = drugs[drugs.DESCRIPTION.str.contains("|".join(words), case=False, na=False)]
    drugs = drugs.assign(day=pd.to_datetime(drugs.START.str[:10], errors="coerce"))
    first = drugs.groupby("PATIENT").day.min().dropna().rename("first").reset_index()

    patients = read(folder, "patients", ["Id", "BIRTHDATE"])
    patients = patients.assign(birth=pd.to_datetime(patients.BIRTHDATE, errors="coerce"))
    cohort = first[first.PATIENT.isin(diabetes)].merge(patients, left_on="PATIENT", right_on="Id")
    cohort = cohort.dropna(subset=["birth"])
    before_birthday = (cohort["first"].dt.month * 100 + cohort["first"].dt.day
                       < cohort.birth.dt.month * 100 + cohort.birth.dt.day)
    age = cohort["first"].dt.year - cohort.birth.dt.year - before_birthday.astype(int)
    adults = cohort[age >= MIN_AGE]

    labs = read(folder, "observations", ["DATE", "PATIENT", "CODE", "VALUE", "UNITS"])
    labs = labs[labs.CODE == LAB]
    value = pd.to_numeric(labs.VALUE, errors="coerce")
    value = value.where(labs.UNITS != "mmol/mol", value * 0.09148 + 2.152)
    valid = labs.UNITS.isin(["%", "mmol/mol"]) & value.between(2, 20) & (value > THRESHOLD)
    labs = labs[valid].assign(day=pd.to_datetime(labs.DATE[valid].str[:10], errors="coerce"))
    joined = adults.merge(labs, on="PATIENT")
    high = joined[joined.day > joined["first"]].PATIENT.nunique()
    return [len(diabetes & set(patients.Id)), len(cohort), len(adults), high]


def main():
    parser = argparse.ArgumentParser(description="Cross-check the research answer")
    parser.add_argument("--data", required=True)
    parser.add_argument("--db", default="output/clinical.duckdb")
    args = parser.parse_args()
    con = duckdb.connect(args.db, read_only=True)
    pipeline, independent = private_research(con), pandas_counts(args.data)
    print("\n".join(report_lines(independent)))
    if pipeline != independent:
        sys.exit("MISMATCH: Pandas and the pipeline disagree. Do not trust the answer yet.")
    print("MATCH: Pandas and the pipeline agree at every step.")


if __name__ == "__main__":
    main()
