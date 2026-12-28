"""Module 4: build the `private` tables, the only ones researchers' queries may read.

Only the columns listed here are copied, so a new input column cannot slip through.
"""
import hashlib
import hmac
import os
import secrets
from pathlib import Path

from src.ingest import IngestError
from src.research import DIAGNOSIS, DRUG, LAB, MIN_AGE, THRESHOLD

# Names, addresses and ID numbers: replaced by a made-up value per patient and field.
IDENTITY = ["SSN", "DRIVERS", "PASSPORT", "PREFIX", "FIRST", "LAST", "SUFFIX", "MAIDEN",
            "BIRTHPLACE", "ADDRESS", "CITY", "STATE", "COUNTY", "ZIP", "LAT", "LON"]
LEAK_CHECK = ["Id", "SSN", "DRIVERS", "PASSPORT", "FIRST", "LAST", "MAIDEN", "ADDRESS"]
MAX_SHIFT_DAYS = 180


def load_key(key_file):
    """PSEUDONYM_KEY if set; otherwise a key created once in a Git-ignored file."""
    key = os.environ.get("PSEUDONYM_KEY", "").strip()
    if not key:
        key_file = Path(key_file)
        if not key_file.exists():
            key_file.write_text(secrets.token_hex(32), encoding="utf-8")
        key = key_file.read_text(encoding="utf-8").strip()
    if len(key) < 16:
        raise IngestError("The pseudonym key must be at least 16 characters")
    return key.encode()


def register_functions(con, key):
    def digest(*parts):
        return hmac.new(key, "\x1f".join(parts).encode(), hashlib.sha256).hexdigest()

    def fake(patient, field, original):
        # Patient fields depend on patient and field only. Visits and payers also need
        # the original value, or all of a patient's visits would become one.
        extra = [original] if field in ("ENCOUNTER", "PAYER") else []
        return f"{field}-{digest(patient, field, *extra)[:16]}"

    def shift_days(patient):
        n = int(digest(patient, "date shift")[:8], 16) % (2 * MAX_SHIFT_DAYS)
        return n - MAX_SHIFT_DAYS if n < MAX_SHIFT_DAYS else n - MAX_SHIFT_DAYS + 1

    for name in ("fake_value", "shift_days"):
        try:
            con.remove_function(name)
        except Exception:  # not registered yet
            pass
    con.create_function("fake_value", fake, ["VARCHAR"] * 3, "VARCHAR")
    con.create_function("shift_days", shift_days, ["VARCHAR"], "INTEGER")


def columns(con, table):
    return {r[0] for r in con.execute(f"DESCRIBE clean.{table}").fetchall()}


def shifted(column):
    return f"CAST({column} + o.days AS DATE)"


def build_private(con, key):
    register_functions(con, key)
    con.execute("CREATE SCHEMA IF NOT EXISTS private")
    # Temporary: the link between real and made-up IDs is never stored.
    con.execute("""CREATE OR REPLACE TEMP TABLE ids AS
        SELECT Id AS original, fake_value(Id, 'Id', Id) AS patient_id,
               shift_days(Id) AS days FROM clean.patients""")

    present = columns(con, "patients")
    identity = "".join(f', fake_value(p.Id, \'{c}\', p."{c}") AS "{c}"'
                       for c in IDENTITY if c in present)
    gender = ", p.GENDER" if "GENDER" in present else ""
    con.execute(f"""CREATE OR REPLACE TABLE private.patients AS
        SELECT o.patient_id, {shifted('p.BIRTHDATE')} AS birth_date,
               {shifted('p.DEATHDATE')} AS death_date{gender}{identity}
        FROM clean.patients p JOIN ids o ON o.original = p.Id""")

    for table, extra in (("conditions", ""), ("medications", ", t.generic_name")):
        links = id_columns(con, table)
        con.execute(f"""CREATE OR REPLACE TABLE private.{table} AS
            SELECT o.patient_id{links}, {shifted('t.START')} AS start_date,
                   {shifted('t.STOP')} AS stop_date, t.CODE AS code{extra}
            FROM clean.{table} t JOIN ids o ON o.original = t.PATIENT""")

    # Text results are left out: free text can contain names.
    con.execute(f"""CREATE OR REPLACE TABLE private.observations AS
        SELECT o.patient_id{id_columns(con, 'observations')}, {shifted('t.DATE')} AS test_date,
               t.CODE AS code, t.value_num, t.UNITS AS units
        FROM clean.observations t JOIN ids o ON o.original = t.PATIENT
        WHERE t.value_num IS NOT NULL""")

    # Age is worked out from the real dates, then only the age is kept.
    con.execute(f"""CREATE OR REPLACE TABLE private.drug_first AS
        WITH first AS (SELECT PATIENT, generic_name, min(START) AS day
                       FROM clean.medications GROUP BY PATIENT, generic_name)
        SELECT o.patient_id, f.generic_name, {shifted('f.day')} AS first_date,
               year(f.day) - year(p.BIRTHDATE)
               - CAST((month(f.day), day(f.day))
                      < (month(p.BIRTHDATE), day(p.BIRTHDATE)) AS INTEGER) AS age_at_first
        FROM first f JOIN clean.patients p ON p.Id = f.PATIENT
        JOIN ids o ON o.original = f.PATIENT""")
    check_no_leaks(con)


def id_columns(con, table):
    present = columns(con, table)
    return "".join(f", fake_value(t.PATIENT, '{c}', t.{c}) AS {c.lower()}_id"
                   for c in ("ENCOUNTER", "PAYER") if c in present)


def check_no_leaks(con):
    """Stop if any original name, address or ID number is found in a private column."""
    present = columns(con, "patients")
    originals = " UNION ".join(f'SELECT "{c}" AS v FROM clean.patients'
                               for c in LEAK_CHECK if c in present)
    text_columns = con.execute("""SELECT table_name, column_name FROM information_schema.columns
        WHERE table_schema = 'private' AND data_type = 'VARCHAR'""").fetchall()
    for table, column in text_columns:
        found = con.execute(f'SELECT 1 FROM private."{table}" WHERE "{column}" IN '
                            f'({originals}) LIMIT 1').fetchone()
        if found:
            raise IngestError(f"Privacy check failed: private.{table}.{column}")


def share_private(con, path):
    """Copy only the private tables into the database that is kept."""
    target = Path(path).as_posix().replace("'", "''")
    con.execute(f"ATTACH '{target}' AS share")
    con.execute("CREATE SCHEMA share.private")
    for table in ("patients", "conditions", "medications", "observations", "drug_first"):
        con.execute(f"CREATE TABLE share.private.{table} AS SELECT * FROM private.{table}")
    con.execute("DETACH share")


def private_research(con):
    """The same question asked of the private tables only."""
    return list(con.execute(f"""
        WITH diabetes AS (
            SELECT DISTINCT patient_id FROM private.conditions WHERE code = '{DIAGNOSIS}'),
        metformin AS (
            SELECT patient_id, min(first_date) AS first_date, min(age_at_first) AS age
            FROM private.drug_first WHERE generic_name LIKE '%{DRUG}%' GROUP BY patient_id),
        high AS (
            SELECT DISTINCT m.patient_id FROM metformin m
            JOIN private.observations o USING (patient_id)
            WHERE o.code = '{LAB}' AND o.value_num > {THRESHOLD} AND o.test_date > m.first_date)
        SELECT count(*), count(*) FILTER (m.patient_id IS NOT NULL),
               count(*) FILTER (m.age >= {MIN_AGE}),
               count(*) FILTER (m.age >= {MIN_AGE} AND h.patient_id IS NOT NULL)
        FROM diabetes d
        LEFT JOIN metformin m USING (patient_id)
        LEFT JOIN high h USING (patient_id)""").fetchone())
