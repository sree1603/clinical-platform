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
Module 1 (ingest) done. Limit: each record must be on one line.

Data: Coherent Data Set, MITRE, CC BY 4.0 (not included in this repository).
