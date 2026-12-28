"""Write output/quality_report.json and .md: counts only, never a data value about a person."""
import json

from src.ingest import IngestError

REASONS = {
    "exact duplicate": "A copy adds no information and would inflate counts.",
    "unknown or rejected patient": "The record cannot be tied to a checked patient.",
    "unrecognised unit for this test": "A unit is converted by a written rule, never guessed.",
    "value outside the plausible range": "The unit label is probably wrong.",
    "bad STOP blanked": "A wrong end date should not lose a valid start date.",
    "bad DEATHDATE blanked": "A wrong death date should not lose the patient.",
    "unit standardised by a rule": "One unit per test makes values comparable.",
    "unit written as null treated as blank": "The word null is not a unit.",
}
OTHER_REASON = "A required value is missing, unreadable or impossible, so it cannot be trusted."


def grouped(con, table, column):
    rows = con.execute(f"SELECT file, {column}, count(*) FROM clean.{table} "
                       f"GROUP BY ALL ORDER BY ALL").fetchall()
    result = {}
    for file, rule, n in rows:
        result.setdefault(file, []).append(
            {"rule": rule, "rows": n, "why": REASONS.get(rule, OTHER_REASON)})
    return result


def blanks_kept(con, table):
    names = [r[0] for r in con.execute(f"DESCRIBE clean.{table}").fetchall()]
    counts = con.execute("SELECT " + ", ".join(
        f'count(*) FILTER ("{c}" IS NULL)' for c in names) + f" FROM clean.{table}").fetchone()
    # value_num is made by the pipeline and is empty for every text result, so it is not listed.
    return {c: n for c, n in zip(names, counts) if n and c != "value_num"}


def build_report(con, ingested, cleaned):
    removed, fixed = grouped(con, "rejected_rows", "reason"), grouped(con, "fixed_rows", "fix")
    files = {}
    for table, (lines, loaded, unreadable) in ingested.items():
        _, kept, dropped = cleaned[table]
        if lines != kept + dropped + unreadable:
            raise IngestError(f"{table}: rows are not all accounted for")
        name = f"{table}.csv"
        files[name] = {"lines_read": lines, "unreadable": unreadable, "loaded": loaded,
                       "kept": kept, "removed": dropped,
                       "removed_by_rule": removed.get(name, []),
                       "changed_by_rule": fixed.get(name, []),
                       "blank_values_kept": blanks_kept(con, table)}
    repeats = con.execute("""SELECT count(*) FROM (
        SELECT 1 FROM clean.observations GROUP BY PATIENT, DATE, CODE
        HAVING count(DISTINCT VALUE) > 1)""").fetchone()[0]
    mixed = con.execute("""SELECT count(*) FROM (
        SELECT code FROM private.observations GROUP BY code
        HAVING count(DISTINCT coalesce(units, '')) > 1)""").fetchone()[0]
    text_left_out = con.execute(
        "SELECT count(*) FROM clean.observations WHERE value_num IS NULL").fetchone()[0]
    names, rows = con.execute("""SELECT count(DISTINCT DESCRIPTION), count(*)
        FROM clean.medications WHERE generic_name <> lower(DESCRIPTION)""").fetchone()
    return {"files": files, "text_results_left_out_of_private": text_left_out,
            "drug_descriptions_normalised": names, "medication_rows_normalised": rows, "same_day_tests_with_different_values_kept": repeats,
            "lab_codes_with_more_than_one_unit": mixed}


def to_markdown(report):
    lines = ["# Data quality report", "",
             "| File | Lines | Unreadable | Loaded | Kept | Removed |", "|---|--:|--:|--:|--:|--:|"]
    for name, f in report["files"].items():
        lines.append(f"| {name} | {f['lines_read']:,} | {f['unreadable']:,} | {f['loaded']:,} "
                     f"| {f['kept']:,} | {f['removed']:,} |")
    lines += ["", "## Rules that removed or changed rows", ""]
    for name, f in report["files"].items():
        for action, key in (("removed", "removed_by_rule"), ("changed", "changed_by_rule")):
            lines += [f"- {name}: {r['rows']:,} {action}, {r['rule']}. {r['why']}" for r in f[key]]
    lines += ["", "## Blank values kept (a blank means unknown or ongoing)", ""]
    for name, f in report["files"].items():
        lines += [f"- {name} {column}: {n:,}" for column, n in f["blank_values_kept"].items()]
    lines += ["", f"Same patient, day and test with different values (kept): "
                  f"{report['same_day_tests_with_different_values_kept']:,}",
              f"Lab codes with more than one unit: {report['lab_codes_with_more_than_one_unit']}",
              f"Text lab results left out of private tables (free text can hold names): "
              f"{report['text_results_left_out_of_private']:,}",
              f"Drug descriptions turned into generic names: "
              f"{report['drug_descriptions_normalised']:,} "
              f"({report['medication_rows_normalised']:,} rows)"]
    return "\n".join(lines) + "\n"


def write_quality_report(con, ingested, cleaned, out_dir):
    report = build_report(con, ingested, cleaned)
    (out_dir / "quality_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    (out_dir / "quality_report.md").write_text(to_markdown(report), encoding="utf-8")
