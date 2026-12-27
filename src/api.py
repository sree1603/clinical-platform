"""Module 5: count patients. Reads the `private` tables only and never returns records.

Start with: uvicorn src.api:app   (interactive page at http://127.0.0.1:8000/docs)
"""
import os
from typing import Literal

import duckdb
from fastapi import FastAPI, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, model_validator

from src.research import MIN_GROUP

REFUSAL = f"Refused: fewer than {MIN_GROUP} patients match."


class CountRequest(BaseModel):
    """Only these filters exist. Unknown fields are rejected, and there is no raw SQL."""
    model_config = ConfigDict(extra="forbid")

    diagnosis_code: str | None = Field(None, min_length=1, max_length=30)
    drug_name: str | None = Field(None, min_length=1, max_length=80,
                                  description="Generic ingredient, such as metformin")
    lab_code: str | None = Field(None, min_length=1, max_length=30)
    operator: Literal[">", ">=", "<", "<=", "="] | None = None
    value: float | None = Field(None, allow_inf_nan=False)
    min_age_at_first_drug: int | None = Field(None, ge=0, le=120)
    lab_after_first_drug: bool = False

    @model_validator(mode="after")
    def filters_make_sense(self):
        lab = [self.lab_code, self.operator, self.value]
        if any(x is not None for x in lab) and any(x is None for x in lab):
            raise ValueError("lab_code, operator and value must be given together")
        if self.min_age_at_first_drug is not None and not self.drug_name:
            raise ValueError("min_age_at_first_drug needs drug_name")
        if self.lab_after_first_drug and not (self.drug_name and self.lab_code):
            raise ValueError("lab_after_first_drug needs drug_name and a lab filter")
        if not (self.diagnosis_code or self.drug_name or self.lab_code):
            raise ValueError("give at least one diagnosis, drug or lab filter")
        return self


def build_query(q):
    """Return (sql, parameters). Every user value is a parameter, never part of the SQL."""
    with_parts, where, params = [], [], {}
    if q.drug_name:
        with_parts.append("""drug AS (
            SELECT patient_id, min(first_date) AS first_date, min(age_at_first) AS age
            FROM private.drug_first
            WHERE list_contains(string_split(generic_name, ' / '), $drug)
            GROUP BY patient_id)""")
        params["drug"] = q.drug_name.strip().lower()
        where.append("p.patient_id IN (SELECT patient_id FROM drug)")
    if q.min_age_at_first_drug is not None:
        where.append("p.patient_id IN (SELECT patient_id FROM drug WHERE age >= $min_age)")
        params["min_age"] = q.min_age_at_first_drug
    if q.diagnosis_code:
        where.append("p.patient_id IN (SELECT patient_id FROM private.conditions "
                     "WHERE code = $diagnosis)")
        params["diagnosis"] = q.diagnosis_code.strip()
    if q.lab_code:
        # The operator comes from the fixed list above, so it is safe to place in the SQL.
        join, after = "", ""
        if q.lab_after_first_drug:
            join, after = "JOIN drug d USING (patient_id)", "AND o.test_date > d.first_date"
        where.append(f"""p.patient_id IN (SELECT o.patient_id FROM private.observations o {join}
            WHERE o.code = $lab AND o.value_num {q.operator} $value {after})""")
        params.update(lab=q.lab_code.strip(), value=q.value)
    prefix = f"WITH {', '.join(with_parts)} " if with_parts else ""
    return f"{prefix}SELECT count(*) FROM private.patients p WHERE {' AND '.join(where)}", params


def create_app(db_path):
    app = FastAPI(title="Mini Clinical Data Platform")

    @app.exception_handler(RequestValidationError)
    def invalid(_request, error):
        # Say what is wrong without repeating what was sent.
        problems = []
        for item in error.errors():
            name = item["loc"][-1]
            field = name if name in CountRequest.model_fields else "request"
            problems.append({"field": field, "problem": item["msg"]})
        return JSONResponse({"detail": problems}, status_code=422)

    @app.post("/count")
    def count(request: CountRequest):
        sql, params = build_query(request)
        try:
            con = duckdb.connect(str(db_path), read_only=True)
        except duckdb.Error:
            raise HTTPException(503, "Data is not ready. Run run.py first.")
        try:
            n = con.execute(sql, params).fetchone()[0]
        finally:
            con.close()
        # Zero gets the same answer as 1 to 9, so a refusal reveals nothing more.
        return {"refused": REFUSAL} if n < MIN_GROUP else {"count": n}

    return app


app = create_app(os.environ.get("CLINICAL_DB", "output/clinical.duckdb"))
