"""Write summaries (no patient IDs or names) for checking the cleaning rules by eye."""

SECTIONS = {
    "Rows removed, by rule":
        "SELECT file, reason, count(*) AS n FROM clean.rejected_rows GROUP BY ALL ORDER BY ALL",
    "Rows changed, by rule":
        "SELECT file, fix, count(*) AS n FROM clean.fixed_rows GROUP BY ALL ORDER BY ALL",
    "Lab codes with more than one unit (raw)": """
        SELECT CODE, any_value(DESCRIPTION) AS test, UNITS, TYPE, count(*) AS n,
               min(TRY_CAST(VALUE AS DOUBLE)) AS low,
               median(TRY_CAST(VALUE AS DOUBLE)) AS middle,
               max(TRY_CAST(VALUE AS DOUBLE)) AS high
        FROM raw.observations
        WHERE CODE IN (SELECT CODE FROM raw.observations GROUP BY CODE
                       HAVING count(DISTINCT coalesce(UNITS, '')) > 1)
        GROUP BY CODE, UNITS, TYPE ORDER BY CODE, UNITS, TYPE""",
    "Blank units by result type (raw)": """
        SELECT TYPE, count(*) AS n FROM raw.observations
        WHERE nullif(trim(UNITS), '') IS NULL GROUP BY TYPE ORDER BY TYPE""",
    "Same patient, time and code with different values (kept)": """
        SELECT CODE, any_value(DESCRIPTION) AS test, count(*) AS groups
        FROM (SELECT PATIENT, DATE, CODE, any_value(DESCRIPTION) AS DESCRIPTION
              FROM raw.observations GROUP BY PATIENT, DATE, CODE
              HAVING count(DISTINCT VALUE) > 1)
        GROUP BY CODE ORDER BY groups DESC, CODE""",
    "Drug names": "SELECT code, generic_name, description FROM clean.drug_names ORDER BY ALL",
}


def write_report(con, path):
    with open(path, "w", encoding="utf-8") as out:
        for title, query in SECTIONS.items():
            result = con.execute(query)
            out.write(f"\n== {title} ==\n")
            out.write(" | ".join(d[0] for d in result.description) + "\n")
            for row in result.fetchall():
                out.write(" | ".join("" if v is None else str(v) for v in row) + "\n")
