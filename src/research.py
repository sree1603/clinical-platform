"""Module 3: answer the research question from the clean tables."""
MIN_GROUP = 10
# The question's values. Boundary tests expect age 18 and 5.7.
# A new diagnosis or lab also needs new STEPS labels; a new lab needs crosscheck.py units.
DIAGNOSIS = "44054006"  # type 2 diabetes
DRUG = "metformin"
LAB = "4548-4"  # HbA1c, %
THRESHOLD = 5.7
MIN_AGE = 18
STEPS = ["type 2 diabetes", f"and took {DRUG}", f"and was {MIN_AGE}+ at first {DRUG}",
         f"and had HbA1c above {THRESHOLD} on a later day"]

COHORT = f"""
WITH diabetes AS (
    SELECT DISTINCT PATIENT AS id FROM clean.conditions WHERE CODE = '{DIAGNOSIS}'),
metformin AS (
    SELECT PATIENT AS id, min(START) AS first_day FROM clean.medications
    WHERE generic_name LIKE '%{DRUG}%'
    GROUP BY PATIENT),
aged AS (  -- age = completed birthdays on the first metformin date
    SELECT m.id, m.first_day, p.BIRTHDATE AS birth,
           year(m.first_day) - year(p.BIRTHDATE)
           - CAST((month(m.first_day), day(m.first_day))
                  < (month(p.BIRTHDATE), day(p.BIRTHDATE)) AS INTEGER) AS age
    FROM metformin m JOIN clean.patients p ON p.Id = m.id),
high AS (
    SELECT a.id, min(o.DATE) AS high_day
    FROM aged a JOIN clean.observations o ON o.PATIENT = a.id
    WHERE o.CODE = '{LAB}' AND o.value_num > {THRESHOLD} AND o.DATE > a.first_day
    GROUP BY a.id)
SELECT d.id, a.birth, a.first_day, a.age, h.high_day,
       a.id IS NOT NULL AS on_metformin,
       coalesce(a.age >= {MIN_AGE}, false) AS adult,
       coalesce(a.age >= {MIN_AGE}, false) AND h.id IS NOT NULL AS counted
FROM diabetes d
LEFT JOIN aged a ON a.id = d.id
LEFT JOIN high h ON h.id = d.id
"""


def research(con):
    """Return the number of patients left after each step; the last one is the answer."""
    con.execute(f"CREATE OR REPLACE TEMP TABLE cohort AS {COHORT}")
    return list(con.execute("""SELECT count(*), count(*) FILTER (on_metformin),
        count(*) FILTER (adult), count(*) FILTER (counted) FROM cohort""").fetchone())


def safe_steps(counts):
    """Hide counts under 10, and steps that reveal a group of 1-9 by subtraction."""
    shown = [None] * len(counts)
    next_shown = None
    for i in range(len(counts) - 1, -1, -1):  # keep the answer, then work backwards
        small_count = counts[i] < MIN_GROUP
        small_drop = next_shown is not None and 0 < counts[i] - next_shown < MIN_GROUP
        if not small_count and not small_drop:
            shown[i] = next_shown = counts[i]
    return shown


def report_lines(counts):
    lines = [f"{step:<42}{'hidden' if n is None else f'{n:,}':>8}"
             for step, n in zip(STEPS, safe_steps(counts))]
    answer = safe_steps(counts)[-1]
    lines.append("ANSWER: " + ("refused (under 10)" if answer is None else str(answer)))
    return lines
