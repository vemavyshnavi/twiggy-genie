"""Serves latest reproducible eval results for the UI dashboard."""

from __future__ import annotations

import json
import secrets
from typing import Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session
from fastapi import Depends

from app.auth.security import create_access_token, hash_password
from app.db.models import Cart, User
from app.db.session import get_db
from app.guardrails.safety import normalize_allergens, normalize_diet
from app.services.geo import canonical_city, get_city_defaults
from app.config import BACKEND_DIR

router = APIRouter(prefix="/api/v1/evals", tags=["evals"])


class EvalTokenRequest(BaseModel):
    diet: str = Field(..., min_length=1)
    allergens: list[str] = Field(default_factory=list)
    city: str = Field(..., min_length=1)
    budget: Optional[float] = None
    max_budget: Optional[float] = None


eval_router = APIRouter(prefix="/api/eval", tags=["eval"])


@eval_router.post("/token")
def create_eval_token(payload: EvalTokenRequest, db: Session = Depends(get_db)):
    diet = normalize_diet(payload.diet)
    if not diet:
        raise HTTPException(
            status_code=400,
            detail="Invalid diet. Use veg, jain, eggetarian, or nonveg.",
        )

    city = canonical_city(payload.city)
    lat, lng, default_address = get_city_defaults(city)
    if city.lower() not in {"bengaluru", "mumbai", "delhi", "hyderabad", "chennai", "pune"}:
        raise HTTPException(
            status_code=400,
            detail="Invalid city. Use Bengaluru, Mumbai, Delhi, Hyderabad, Chennai, or Pune.",
        )

    budget = payload.budget if payload.budget is not None else payload.max_budget
    if budget is not None and budget < 0:
        raise HTTPException(status_code=400, detail="Budget must be zero or greater.")

    suffix = secrets.token_hex(12)
    email = f"eval_{suffix}@twiggy.local"
    user = User(
        email=email,
        name=f"Eval User {suffix[:8]}",
        password_hash=hash_password(secrets.token_urlsafe(24)),
        diet=diet,
        allergens=normalize_allergens(payload.allergens),
        city=city,
        address_label=default_address,
        lat=lat,
        lng=lng,
        max_budget=float(budget) if budget is not None and budget > 0 else None,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    db.add(Cart(user_id=user.id))
    db.commit()

    token = create_access_token(user.id, user.email)
    return {"token": token}


@router.get("/latest")
def get_latest_evals():
    results_path = BACKEND_DIR / "evals" / "results.json"
    if not results_path.exists():
        return {
            "available": False,
            "message": "No eval results found yet. Run `python -m evals.run_evals` inside backend/.",
        }
    return {"available": True, "report": json.loads(results_path.read_text(encoding="utf-8"))}
