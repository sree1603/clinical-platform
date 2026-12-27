# Mini Clinical Data Platform

Turns four raw CSV files into a cleaned, de-identified DuckDB store that answers count-only queries.

## Setup
Needs a **stable** Python 3.10 or newer (not an alpha, beta or release candidate).

    python -m venv .venv
    .venv\Scripts\activate          # Mac/Linux: source .venv/bin/activate
    pip install -r requirements.txt

## Run the pipeline (one command)
    python run.py --data <folder with patients, conditions, medications and observations CSVs>

It prints rows loaded, kept and removed, then the research answer. Results go to `output/`:

| File | What it holds |
|---|---|
| `clinical.duckdb` | `raw`, `clean` and `private` tables. **Holds identifiers: never share it.** |
| `rejected_rows.csv`, `fixed_rows.csv` | file, line number and reason for every removed or changed row |
| `inspect.txt` | rule counts, unit and drug name summaries |
| `research_answer.txt` | the answer, step by step |

The made-up IDs use `PSEUDONYM_KEY` if set; otherwise a key is created once in `pseudonym.key`.
Never commit that file.

## Demo and tests
    python demo.py                  # research answer and bad inputs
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

Counts under 10, including zero, are refused.

## Layout
    run.py          the pipeline
    demo.py         the demo
    src/            ingest, clean, research, privacy, api
    rules/          unit conversions and drug name exceptions
    tests/

Data: Coherent Data Set, MITRE, CC BY 4.0 (not included in this repository).
