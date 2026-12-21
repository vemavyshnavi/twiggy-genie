"""Serves latest reproducible eval results for the UI dashboard."""

from __future__ import annotations

import json
from fastapi import APIRouter

from app.config import BACKEND_DIR

router = APIRouter(prefix="/api/v1/evals", tags=["evals"])


@router.get("/latest")
def get_latest_evals():
    results_path = BACKEND_DIR / "evals" / "results.json"
    if not results_path.exists():
        return {
            "available": False,
            "message": "No eval results found yet. Run `python -m evals.run_evals` inside backend/.",
        }
    return {"available": True, "report": json.loads(results_path.read_text(encoding="utf-8"))}
