"""Authentication utilities: bcrypt passwords, JWT tokens, and hashed MCP API keys."""

from __future__ import annotations

import hashlib
import secrets
from datetime import datetime, timedelta, timezone
from typing import Optional

import bcrypt
import jwt
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.config import settings
from app.db.models import ApiToken, User
from app.db.session import get_db

bearer_scheme = HTTPBearer(auto_error=False)


def hash_password(password: str) -> str:
    salt = bcrypt.gensalt()
    return bcrypt.hashpw(password.encode("utf-8"), salt).decode("utf-8")


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return bcrypt.checkpw(password.encode("utf-8"), password_hash.encode("utf-8"))
    except Exception:
        return False


def create_access_token(user_id: int, email: str) -> str:
    expire = datetime.now(timezone.utc) + timedelta(minutes=settings.jwt_expires_minutes)
    payload = {
        "sub": str(user_id),
        "email": email,
        "type": "access",
        "exp": expire,
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm=settings.jwt_algorithm)


def decode_access_token(token: str) -> Optional[dict]:
    try:
        payload = jwt.decode(token, settings.jwt_secret, algorithms=[settings.jwt_algorithm])
        if payload.get("type") != "access":
            return None
        return payload
    except jwt.PyJWTError:
        return None


def hash_api_token(raw_token: str) -> str:
    """SHA-256 hash stored in DB so raw MCP tokens are never persisted in plaintext."""
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def generate_api_token() -> tuple[str, str, str]:
    """Return (raw_token, prefix, sha256_hash)."""
    raw = f"twg_{secrets.token_urlsafe(30)}"
    prefix = raw[:12]
    return raw, prefix, hash_api_token(raw)


def resolve_user_from_token(raw_token: str, db: Session) -> Optional[User]:
    """Accept either a web JWT or a personal MCP Bearer API key (twg_...)."""
    if not raw_token:
        return None

    token = raw_token.strip()
    if token.startswith("Bearer "):
        token = token[7:].strip()

    # 1. Try hashed personal MCP API token first
    if token.startswith("twg_"):
        token_hash = hash_api_token(token)
        api_tok = (
            db.query(ApiToken)
            .filter(ApiToken.token_hash == token_hash, ApiToken.is_active.is_(True))
            .first()
        )
        if api_tok:
            api_tok.last_used_at = datetime.now(timezone.utc)
            db.commit()
            return db.query(User).filter(User.id == api_tok.user_id).first()
        return None

    # 2. Try JWT
    payload = decode_access_token(token)
    if payload and "sub" in payload:
        try:
            uid = int(payload["sub"])
        except ValueError:
            return None
        return db.query(User).filter(User.id == uid).first()

    # 3. Fallback: try API token hash anyway (in case client uses custom prefix)
    token_hash = hash_api_token(token)
    api_tok = (
        db.query(ApiToken)
        .filter(ApiToken.token_hash == token_hash, ApiToken.is_active.is_(True))
        .first()
    )
    if api_tok:
        api_tok.last_used_at = datetime.now(timezone.utc)
        db.commit()
        return db.query(User).filter(User.id == api_tok.user_id).first()

    return None


def get_current_user(
    request: Request,
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> User:
    raw = credentials.credentials if credentials else request.headers.get("X-API-Key", "")
    user = resolve_user_from_token(raw, db)
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing or invalid authentication token. Provide a valid Bearer JWT or MCP API key.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return user
