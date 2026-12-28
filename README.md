# Mini Clinical Data Platform

Turns four raw CSV files into a cleaned, de-identified DuckDB store that answers count-only queries.

**Research answer: 66 patients** (382 with diabetes, 215 also on metformin, 215 of them adults,
66 with a later HbA1c above 5.7).

Design, limits and AI log: [DESIGN_one_page.pdf](DESIGN_one_page.pdf)

## Setup
Needs a **stable** Python 3.12 to 3.14 (not an alpha, beta or release candidate). Tested on 3.14.11.

    python -m venv .venv
    .venv\Scripts\activate          # Mac/Linux: source .venv/bin/activate
    pip install -r requirements.txt

## Run the pipeline (one command)
    python run.py --data <folder with patients, conditions, medications and observations CSVs>

It prints rows loaded, kept and removed, then the research answer. Results go to `output/`:

| File | What it holds |
|---|---|
| `clinical.duckdb` | `private` tables only. Raw and clean tables are built in a temporary database that is deleted. |
| `rejected_rows.csv`, `fixed_rows.csv` | file, line number and reason for every removed or changed row |
| `quality_report.md`, `.json` | rows loaded, kept and removed, and every rule with its count and reason |
| `inspect.txt` | rule counts, unit and drug name summaries |
| `research_answer.txt` | the answer, step by step |

The made-up IDs use `PSEUDONYM_KEY` if set; otherwise a key is created once in `pseudonym.key`.
Never commit that file.

## Demo and tests
    python demo.py       # run run.py first; shows the answer, bad inputs and a two-query attack
    python -m pytest -q

## Query API
    uvicorn src.api:app             # then open http://127.0.0.1:8000/docs

`POST /count`, with filters that can be combined:

| Field | Meaning |
|---|---|
| `diagnosis_code` | SNOMED code |
| `drug_name` | generic ingredient |
| `lab_code`, `operator`, `value` | LOINC code and a numeric condition |
| `min_age_at_first_drug` | completed birthdays at the first date of `drug_name` |
| `lab_after_first_drug` | the lab date is a later day than the first drug date |

Refused: counts under 10 (including zero), a filter that leaves out 1 to 9 patients, and a
patient set that differs from an earlier answer by 1 to 9. The leftover rule is not applied to
`lab_after_first_drug`; only the history rule covers that filter. The history lives in memory, so it
resets on restart, and it cannot stop every combination or people working together.

## Cross-check
    python crosscheck.py --data <folder>    # Pandas recomputes the answer from the raw files

## Data decisions
| Case | Decision and why |
|---|---|
| Dates and timestamps | The calendar date as written is kept, with no time zone conversion, as the question asks. |
| Exact repeats | One is kept; copies add nothing and inflate counts. |
| Different values, same patient, day and test | All kept: there is no way to know which is right. |
| Blank STOP or DEATHDATE | Kept: it means ongoing or not recorded. |
| Blank result, start date, code or patient | Row removed: it cannot be used. |
| Blank units on text results | Kept: text has no unit. |
| Bad STOP or DEATHDATE | That value is blanked, the row is kept. |
| Mixed units | Converted by `rules/units.csv`; unknown units and implausible values are removed. |
| Unknown patients | Removed: the record cannot be tied to anyone checked. |

## Layout
    run.py          the pipeline
    demo.py         the demo
    src/            ingest, clean, research, privacy, api
    rules/          unit conversions, brand names and drug name exceptions
    tests/

Data: Coherent Data Set, MITRE, CC BY 4.0 (not included in this repository).
