"""Module 1: load the four CSV files into DuckDB as text (schema `raw`)."""
import csv
import tempfile
from pathlib import Path

# File name -> columns the pipeline cannot work without.
REQUIRED = {
    "patients": {"Id", "BIRTHDATE", "DEATHDATE"},
    "conditions": {"START", "STOP", "PATIENT", "CODE", "DESCRIPTION"},
    "medications": {"START", "STOP", "PATIENT", "CODE", "DESCRIPTION"},
    "observations": {"DATE", "PATIENT", "CODE", "DESCRIPTION", "VALUE", "UNITS", "TYPE"},
}
LINE_COL = "_line"


class IngestError(Exception):
    """A problem that makes it unsafe to continue."""


def open_csv(path):
    # utf-8-sig drops a byte-order mark; bad bytes become U+FFFD so we can reject them.
    return open(path, encoding="utf-8-sig", errors="replace", newline="")


def parse_line(line):
    """Split one line into fields, or raise csv.Error if the quoting is broken."""
    return next(csv.reader([line.rstrip("\r\n")], strict=True), [])


def read_header(path):
    with open_csv(path) as f:
        try:
            return parse_line(f.readline())
        except csv.Error:
            raise IngestError(f"{path.name}: the header line cannot be read")


def check_inputs(data_dir):
    """Fail early, before loading anything. Returns {table: header}."""
    headers = {}
    for name, required in REQUIRED.items():
        path = data_dir / f"{name}.csv"
        if not path.is_file():
            raise IngestError(f"Missing file: {path}")
        header = read_header(path)
        missing = required - set(header)
        if missing:
            raise IngestError(f"{path.name}: missing columns {sorted(missing)}")
        if len(set(header)) != len(header) or LINE_COL in header:
            raise IngestError(f"{path.name}: duplicate or reserved column names")
        headers[name] = header
    return headers


def bad_line_reason(line, width):
    """Return (fields, None) for a good line, or (None, reason). Reasons hold no data values."""
    if "\ufffd" in line:
        return None, "invalid UTF-8 text"
    if "\x00" in line:
        return None, "contains a NUL byte"
    try:
        fields = parse_line(line)
    except csv.Error:
        return None, "broken quoting"
    if not fields:
        return None, "empty line"
    if len(fields) != width:
        return None, f"expected {width} fields, found {len(fields)}"
    return fields, None


def screen_file(path, header, staged_path, rejects):
    """Copy readable lines to staged_path with their line number; collect the rest."""
    total = 0
    with open_csv(path) as src, open(staged_path, "w", encoding="utf-8", newline="") as out:
        writer = csv.writer(out)
        writer.writerow([LINE_COL, *header])
        src.readline()  # header
        for line_no, line in enumerate(src, start=2):
            total += 1
            fields, reason = bad_line_reason(line, len(header))
            if reason:
                rejects.append((path.name, line_no, reason))
            else:
                writer.writerow([line_no, *fields])
    return total


def load_table(con, table, header, staged_path):
    columns = {name: "VARCHAR" for name in [LINE_COL, *header]}
    con.execute(
        f"""CREATE OR REPLACE TABLE raw.{table} AS
            SELECT * FROM read_csv(?, header=true, auto_detect=false, columns={columns},
                                   delim=',', quote='"', escape='"')""",
        [str(staged_path)],
    )
    return con.execute(f"SELECT count(*) FROM raw.{table}").fetchone()[0]


def ingest(data_dir, con, work_dir):
    """Load all files. Returns {table: (lines_read, loaded, rejected)}."""
    data_dir = Path(data_dir)
    headers = check_inputs(data_dir)
    con.execute("CREATE SCHEMA IF NOT EXISTS raw")
    con.execute("CREATE SCHEMA IF NOT EXISTS clean")
    con.execute(
        "CREATE OR REPLACE TABLE clean.rejected_rows "
        "(file VARCHAR, line_no BIGINT, reason VARCHAR)"
    )
    report = {}
    # Staged copies hold identifiers, so they live in a folder that deletes itself.
    with tempfile.TemporaryDirectory(dir=work_dir) as tmp:
        for table, header in headers.items():
            rejects = []
            staged = Path(tmp) / f"{table}.csv"
            total = screen_file(data_dir / f"{table}.csv", header, staged, rejects)
            loaded = load_table(con, table, header, staged)
            if rejects:
                con.executemany("INSERT INTO clean.rejected_rows VALUES (?, ?, ?)", rejects)
            if loaded + len(rejects) != total:
                raise IngestError(f"{table}: {total} lines read but {loaded} loaded "
                                  f"and {len(rejects)} rejected")
            report[table] = (total, loaded, len(rejects))
    return report
