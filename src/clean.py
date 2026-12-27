"""Module 2: turn the text tables in `raw` into trustworthy tables in `clean`."""
import csv
from pathlib import Path

from src.drugs import generic_name
from src.ingest import LINE_COL, IngestError

RULES = Path(__file__).resolve().parent.parent / "rules"
DATE_PATTERN = (r"\d{4}-\d{2}-\d{2}"
                r"(T([01]\d|2[0-3]):[0-5]\d:[0-5]\d(\.\d+)?(Z|[+-]\d{2}:?\d{2}))?")


def columns_of(con, table):
    return [r[0] for r in con.execute(f"DESCRIBE raw.{table}").fetchall() if r[0] != LINE_COL]


def stage(con, table):
    """Trim text, turn empty into NULL and number exact copies (1 = first one seen)."""
    cols = columns_of(con, table)
    trimmed = ", ".join(f'nullif(trim("{c}"), \'\') AS "{c}"' for c in cols)
    names = ", ".join(f'"{c}"' for c in cols)
    con.execute(f"""
        CREATE OR REPLACE TEMP TABLE staged AS
        SELECT *, row_number() OVER (PARTITION BY {names} ORDER BY line_no) AS copy_no
        FROM (SELECT CAST({LINE_COL} AS BIGINT) AS line_no, {trimmed} FROM raw.{table})""")


def publish(con, table, select):
    """Log rows of `checked` that have a reason; the rest become clean.<table>."""
    con.execute(f"INSERT INTO clean.rejected_rows "
                f"SELECT '{table}.csv', line_no, reason FROM checked WHERE reason IS NOT NULL")
    con.execute(f"CREATE OR REPLACE TABLE clean.{table} AS "
                f"SELECT {select} FROM checked WHERE reason IS NULL")
    loaded, kept, removed = con.execute(f"""SELECT
        (SELECT count(*) FROM raw.{table}), (SELECT count(*) FROM clean.{table}),
        (SELECT count(*) FROM checked WHERE reason IS NOT NULL)""").fetchone()
    if loaded != kept + removed:
        raise IngestError(f"{table}: {loaded} loaded but {kept} kept and {removed} removed")
    return loaded, kept, removed


def log_fix(con, table, condition, fix):
    con.execute(f"INSERT INTO clean.fixed_rows SELECT '{table}.csv', line_no, '{fix}' "
                f"FROM checked WHERE reason IS NULL AND ({condition})")


def clean_patients(con):
    stage(con, "patients")
    con.execute("""
        CREATE OR REPLACE TEMP TABLE checked AS
        SELECT *, CASE
            WHEN copy_no > 1 THEN 'exact duplicate'
            WHEN Id IS NULL THEN 'missing patient Id'
            WHEN row_number() OVER (PARTITION BY Id, copy_no = 1 ORDER BY line_no) > 1
                THEN 'repeated patient Id with different details'
            WHEN birth IS NULL THEN 'missing or unreadable BIRTHDATE'
            WHEN birth > current_date THEN 'BIRTHDATE in the future'
        END AS reason
        FROM (SELECT *, day_of(BIRTHDATE) AS birth, day_of(DEATHDATE) AS death FROM staged)""")
    bad_death = "DEATHDATE IS NOT NULL AND (death IS NULL OR death < birth)"
    log_fix(con, "patients", bad_death, "bad DEATHDATE blanked")
    return publish(con, "patients", f"""* EXCLUDE (copy_no, reason, birth, death)
        REPLACE (birth AS BIRTHDATE,
                 CASE WHEN {bad_death} THEN NULL ELSE death END AS DEATHDATE)""")


def clean_events(con, table):
    """conditions.csv and medications.csv share the START/STOP layout."""
    stage(con, table)
    con.execute("""
        CREATE OR REPLACE TEMP TABLE checked AS
        SELECT s.*, CASE
            WHEN s.copy_no > 1 THEN 'exact duplicate'
            WHEN p.Id IS NULL THEN 'unknown or rejected patient'
            WHEN s.CODE IS NULL THEN 'missing CODE'
            WHEN s.first_day IS NULL THEN 'missing or unreadable START'
            WHEN s.first_day < p.BIRTHDATE THEN 'START before birth'
            WHEN s.first_day > current_date THEN 'START in the future'
        END AS reason
        FROM (SELECT *, day_of(START) AS first_day, day_of(STOP) AS last_day FROM staged) s
        LEFT JOIN clean.patients p ON p.Id = s.PATIENT""")
    bad_stop = "STOP IS NOT NULL AND (last_day IS NULL OR last_day < first_day)"
    log_fix(con, table, bad_stop, "bad STOP blanked")
    return publish(con, table, f"""* EXCLUDE (copy_no, reason, first_day, last_day)
        REPLACE (first_day AS START,
                 CASE WHEN {bad_stop} THEN NULL ELSE last_day END AS STOP)""")


def load_rules(con):
    con.execute("CREATE OR REPLACE TEMP TABLE unit_rules "
                "(code VARCHAR, from_unit VARCHAR, to_unit VARCHAR, factor DOUBLE, shift DOUBLE, "
                "low DOUBLE, high DOUBLE)")
    with open(RULES / "units.csv", encoding="utf-8", newline="") as f:
        rows = [tuple(v or None for v in r.values()) for r in csv.DictReader(f)]
    con.executemany("INSERT INTO unit_rules VALUES (?, ?, ?, ?, ?, ?, ?)", rows)
    if con.execute("SELECT 1 FROM unit_rules GROUP BY code "
                   "HAVING count(DISTINCT to_unit) > 1").fetchone():
        raise IngestError("rules/units.csv: a code has more than one target unit")


def clean_observations(con):
    stage(con, "observations")
    load_rules(con)
    # Some exports write the word "null" for a missing unit.
    con.execute("ALTER TABLE staged ADD COLUMN null_word BOOLEAN DEFAULT false")
    con.execute("UPDATE staged SET null_word = true, UNITS = NULL WHERE lower(UNITS) = 'null'")
    # Target unit of a test: the written rule, else the unit most of its rows use.
    con.execute("""
        CREATE OR REPLACE TEMP TABLE targets AS
        WITH usual AS (
            SELECT CODE AS code, UNITS AS unit FROM staged
            WHERE TYPE = 'numeric' AND UNITS IS NOT NULL AND copy_no = 1
            GROUP BY CODE, UNITS
            QUALIFY row_number() OVER (PARTITION BY CODE ORDER BY count(*) DESC, UNITS) = 1),
        written AS (SELECT DISTINCT code, to_unit AS unit FROM unit_rules)
        SELECT code, coalesce(written.unit, usual.unit) AS unit
        FROM usual FULL JOIN written USING (code)""")
    con.execute("""
        CREATE OR REPLACE TEMP TABLE checked AS
        SELECT s.*, t.unit AS target, r.factor, r.shift, r.low, r.high, CASE
            WHEN s.copy_no > 1 THEN 'exact duplicate'
            WHEN p.Id IS NULL THEN 'unknown or rejected patient'
            WHEN s.CODE IS NULL THEN 'missing CODE'
            WHEN s.day IS NULL THEN 'missing or unreadable DATE'
            WHEN s.day < p.BIRTHDATE THEN 'DATE before birth'
            WHEN s.day > current_date THEN 'DATE in the future'
            WHEN s.VALUE IS NULL THEN 'blank VALUE'
            WHEN s.TYPE = 'numeric' AND (s.number IS NULL OR NOT isfinite(s.number))
                THEN 'numeric result is not a number'
            WHEN s.TYPE = 'numeric' AND t.unit IS NOT NULL AND s.UNITS IS NULL
                THEN 'missing unit'
            WHEN s.TYPE = 'numeric' AND s.UNITS <> t.unit AND r.factor IS NULL
                THEN 'unrecognised unit for this test'
            WHEN s.TYPE = 'numeric' AND (s.number * r.factor + r.shift < r.low
                                         OR s.number * r.factor + r.shift > r.high)
                THEN 'value outside the plausible range'
        END AS reason
        FROM (SELECT *, day_of(DATE) AS day, TRY_CAST(VALUE AS DOUBLE) AS number FROM staged) s
        LEFT JOIN clean.patients p ON p.Id = s.PATIENT
        LEFT JOIN targets t ON t.code = s.CODE
        LEFT JOIN unit_rules r ON r.code = s.CODE AND r.from_unit = s.UNITS""")
    converted = "TYPE = 'numeric' AND UNITS <> target"
    log_fix(con, "observations", converted, "unit standardised by a rule")
    log_fix(con, "observations", "null_word", "unit written as null treated as blank")
    return publish(con, "observations", f"""
        * EXCLUDE (copy_no, reason, day, number, target, factor, shift, low, high, null_word)
        REPLACE (day AS DATE,
                 CASE WHEN TYPE = 'numeric' THEN target ELSE UNITS END AS UNITS),
        CASE WHEN TYPE <> 'numeric' THEN NULL
             WHEN {converted} THEN number * factor + shift
             ELSE number END AS value_num""")


def add_generic_names(con):
    with open(RULES / "drug_names.csv", encoding="utf-8", newline="") as f:
        exceptions = {r["code"]: r["generic_name"] for r in csv.DictReader(f)}
    pairs = con.execute("SELECT DISTINCT CODE, DESCRIPTION FROM clean.medications").fetchall()
    con.execute("CREATE OR REPLACE TABLE clean.drug_names "
                "(code VARCHAR, description VARCHAR, generic_name VARCHAR)")
    if pairs:
        con.executemany("INSERT INTO clean.drug_names VALUES (?, ?, ?)",
                        [(c, d, exceptions.get(c) or generic_name(d or "")) for c, d in pairs])
    con.execute("""CREATE OR REPLACE TABLE clean.medications AS
        SELECT m.*, n.generic_name FROM clean.medications m
        LEFT JOIN clean.drug_names n
          ON n.code = m.CODE AND n.description IS NOT DISTINCT FROM m.DESCRIPTION""")


def clean(con):
    """Returns {table: (loaded, kept, removed)}."""
    con.execute(f"""CREATE OR REPLACE TEMP MACRO day_of(x) AS
        CASE WHEN regexp_full_match(x, '{DATE_PATTERN}')
             THEN TRY_CAST(substr(x, 1, 10) AS DATE) END""")
    con.execute("CREATE OR REPLACE TABLE clean.fixed_rows "
                "(file VARCHAR, line_no BIGINT, fix VARCHAR)")
    report = {"patients": clean_patients(con)}  # first: the others check against it
    report["conditions"] = clean_events(con, "conditions")
    report["medications"] = clean_events(con, "medications")
    report["observations"] = clean_observations(con)
    add_generic_names(con)
    return report
