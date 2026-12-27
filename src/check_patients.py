"""Hand check: show two counted and two excluded patients. Screen only; never share it."""
import duckdb

from src.research import research

con = duckdb.connect("output/clinical.duckdb", read_only=True)
research(con)
for label, keep in (("COUNTED", "counted"), ("EXCLUDED", "NOT counted AND on_metformin")):
    print(f"\n{label}: id, birth, first metformin, age, first later HbA1c above 5.7")
    rows = con.execute(f"SELECT id, birth, first_day, age, high_day FROM cohort "
                       f"WHERE {keep} ORDER BY id LIMIT 2").fetchall()
    for row in rows:
        print("  " + ", ".join("none" if v is None else str(v) for v in row))
