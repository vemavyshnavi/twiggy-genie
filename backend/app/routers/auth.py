"""Authentication, user preferences, and personal MCP API token management."""

from __future__ import annotations

import secrets
from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.auth.security import (
    create_access_token,
    generate_api_token,
    get_current_user,
    hash_password,
    verify_password,
)
from app.config import settings
from app.db.models import ApiToken, Cart, User
from app.db.session import get_db
from app.guardrails.safety import looks_like_injected_address, normalize_allergens
from app.services.commerce import invalidate_pending_order_approvals, serialize_user
from app.services.geo import CITY_CENTERS, canonical_city, get_city_defaults

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])


class RegisterRequest(BaseModel):
    email: str = Field(..., min_length=5, max_length=255)
    name: str = Field(..., min_length=1, max_length=120)
    password: str = Field(..., min_length=6, max_length=128)
    diet: str = Field(default="veg")
    allergens: list[str] = Field(default_factory=list)
    city: str = Field(default="Bengaluru")
    address_label: Optional[str] = None
    max_budget: Optional[float] = Field(default=None, ge=50)


class LoginRequest(BaseModel):
    email: str
    password: str


class UpdateProfileRequest(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=120)
    diet: Optional[str] = None
    allergens: Optional[list[str]] = None
    city: Optional[str] = None
    address_label: Optional[str] = None
    lat: Optional[float] = None
    lng: Optional[float] = None
    max_budget: Optional[float] = Field(default=None, ge=0)


class CreateTokenRequest(BaseModel):
    name: str = Field(default="External MCP Client", min_length=1, max_length=100)


VALID_DIETS = {"veg", "egg", "nonveg", "jain"}


@router.get("/cities")
def list_cities():
    return {
        "cities": [
            {"name": name, "lat": coords[0], "lng": coords[1], "default_address": coords[2]}
            for name, coords in CITY_CENTERS.items()
        ]
    }


@router.post("/register", status_code=status.HTTP_201_CREATED)
def register(payload: RegisterRequest, db: Session = Depends(get_db)):
    email = payload.email.strip().lower()
    if "@" not in email:
        raise HTTPException(status_code=400, detail="Invalid email address.")
    if db.query(User).filter(User.email == email).first():
        raise HTTPException(status_code=409, detail="An account with this email already exists.")

    diet = payload.diet.strip().lower()
    if diet not in VALID_DIETS:
        raise HTTPException(status_code=400, detail=f"Invalid diet. Choose one of: {sorted(VALID_DIETS)}")

    lat, lng, default_label = get_city_defaults(payload.city)
    addr = (payload.address_label or default_label).strip()
    if looks_like_injected_address(addr):
        raise HTTPException(status_code=422, detail="Suspicious delivery address rejected.")

    user = User(
        email=email,
        name=payload.name.strip(),
        password_hash=hash_password(payload.password),
        diet=diet,
        allergens=normalize_allergens(payload.allergens),
        city=canonical_city(payload.city),
        address_label=addr,
        lat=lat,
        lng=lng,
        max_budget=payload.max_budget,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    db.add(Cart(user_id=user.id))
    db.commit()

    token = create_access_token(user.id, user.email)
    return {"access_token": token, "token_type": "bearer", "user": serialize_user(user)}


@router.post("/demo", status_code=status.HTTP_201_CREATED)
def create_demo_user(db: Session = Depends(get_db)):
    """Give each visitor their own new demo account. There is no shared login or password to leak."""
    hour_ago = datetime.now(timezone.utc) - timedelta(hours=1)
    recent = db.query(User).filter(User.email.like("demo\\_%@twiggy.local", escape="\\"), User.created_at > hour_ago)
    if recent.count() >= settings.demo_users_per_hour:
        raise HTTPException(status_code=429, detail="Too many demo accounts right now. Please register instead.")

    lat, lng, address = get_city_defaults("Bengaluru")
    user = User(
        email=f"demo_{secrets.token_hex(12)}@twiggy.local",
        name="Demo Guest",
        password_hash="!",  # not a bcrypt hash, so no password can ever log in to this account
        diet="veg",
        allergens=["peanut"],
        city="Bengaluru",
        address_label=address,
        lat=lat,
        lng=lng,
    )
    db.add(user)
    db.flush()
    db.add(Cart(user_id=user.id))
    db.commit()
    db.refresh(user)
    token = create_access_token(user.id, user.email)
    return {"access_token": token, "token_type": "bearer", "user": serialize_user(user)}


@router.post("/login")
def login(payload: LoginRequest, db: Session = Depends(get_db)):
    email = payload.email.strip().lower()
    user = db.query(User).filter(User.email == email).first()
    if not user or not verify_password(payload.password, user.password_hash):
        raise HTTPException(status_code=401, detail="Invalid email or password.")
    token = create_access_token(user.id, user.email)
    return {"access_token": token, "token_type": "bearer", "user": serialize_user(user)}


@router.get("/me")
def get_me(user: User = Depends(get_current_user)):
    return {"user": serialize_user(user)}


@router.patch("/me")
def update_me(payload: UpdateProfileRequest, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if payload.name is not None:
        user.name = payload.name.strip()
    if payload.diet is not None:
        diet = payload.diet.strip().lower()
        if diet not in VALID_DIETS:
            raise HTTPException(status_code=400, detail=f"Invalid diet. Choose one of: {sorted(VALID_DIETS)}")
        user.diet = diet
    if payload.allergens is not None:
        user.allergens = normalize_allergens(payload.allergens)
    if payload.city is not None:
        city = canonical_city(payload.city)
        lat, lng, default_label = get_city_defaults(city)
        user.city = city
        if payload.lat is None:
            user.lat = lat
        if payload.lng is None:
            user.lng = lng
        if payload.address_label is None:
            user.address_label = default_label
    if payload.address_label is not None:
        addr = payload.address_label.strip()
        if looks_like_injected_address(addr):
            raise HTTPException(status_code=422, detail="Suspicious delivery address rejected by guardrail.")
        user.address_label = addr
    if payload.lat is not None:
        user.lat = float(payload.lat)
    if payload.lng is not None:
        user.lng = float(payload.lng)
    if payload.max_budget is not None:
        user.max_budget = None if payload.max_budget == 0 else float(payload.max_budget)

    if any(
        value is not None
        for value in (
            payload.diet,
            payload.allergens,
            payload.city,
            payload.address_label,
            payload.lat,
            payload.lng,
            payload.max_budget,
        )
    ):
        invalidate_pending_order_approvals(db, user.id)

    db.commit()
    db.refresh(user)
    return {"user": serialize_user(user)}


@router.get("/tokens")
def list_tokens(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    rows = (
        db.query(ApiToken)
        .filter(ApiToken.user_id == user.id)
        .order_by(ApiToken.created_at.desc())
        .all()
    )
    return {
        "tokens": [
            {
                "id": t.id,
                "name": t.name,
                "token_prefix": t.token_prefix,
                "is_active": t.is_active,
                "created_at": t.created_at.isoformat() if t.created_at else None,
                "last_used_at": t.last_used_at.isoformat() if t.last_used_at else None,
            }
            for t in rows
        ]
    }


@router.post("/tokens", status_code=status.HTTP_201_CREATED)
def create_token(payload: CreateTokenRequest, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    raw, prefix, tok_hash = generate_api_token()
    tok = ApiToken(
        user_id=user.id,
        name=payload.name.strip(),
        token_prefix=prefix,
        token_hash=tok_hash,
        is_active=True,
    )
    db.add(tok)
    db.commit()
    db.refresh(tok)
    return {
        "id": tok.id,
        "name": tok.name,
        "token_prefix": tok.token_prefix,
        "token": raw,  # shown ONCE only!
        "created_at": tok.created_at.isoformat() if tok.created_at else None,
    }


@router.delete("/tokens/{token_id}")
def revoke_token(token_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    tok = db.query(ApiToken).filter(ApiToken.id == token_id, ApiToken.user_id == user.id).first()
    if not tok:
        raise HTTPException(status_code=404, detail="Token not found.")
    tok.is_active = False
    db.commit()
    return {"revoked": True, "id": token_id}
