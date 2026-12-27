# Mini Clinical Data Platform

## Setup (Python 3.10+)
    python -m venv .venv
    .venv\Scripts\activate        # Mac/Linux: source .venv/bin/activate
    pip install -r requirements.txt

## Run
    python run.py --data <folder with the four CSV files>

## Test
    python -m pytest -q

## Status
Modules 1 (ingest), 2 (clean) and 3 (research query) built.
Limit: a 29 February birthday counts from 1 March in other years. Limit: each record must be on one line.

Data: Coherent Data Set, MITRE, CC BY 4.0 (not included in this repository).
