from __future__ import annotations

import json
import secrets
import sys
from pathlib import Path

import pytest
from pydantic import ValidationError
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

BACKEND_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND_DIR))

from app.config import DEVELOPMENT_JWT_SECRET, Settings
from app.db import seed
from app.db.models import ApiToken, User


def _settings(app_env: str) -> Settings:
    return Settings(
        _env_file=None,
        app_env=app_env,
        jwt_secret=secrets.token_urlsafe(32) if app_env == "production" else DEVELOPMENT_JWT_SECRET,
        demo_user_email="local-demo@example.test",
        demo_user_password="local-test-password",
        demo_mcp_token="twg_local_test_token",
    )


def test_development_settings_keep_local_defaults():
    settings = Settings(_env_file=None, app_env="development")
    assert settings.app_env == "development"
    assert settings.is_production is False
    assert settings.jwt_secret == DEVELOPMENT_JWT_SECRET


@pytest.mark.parametrize(
    "jwt_secret",
    [
        DEVELOPMENT_JWT_SECRET,
        "change-me-to-a-long-random-string-in-production",
        "too-short",
    ],
)
def test_production_rejects_default_and_weak_jwt_secrets(jwt_secret: str):
    with pytest.raises(ValidationError, match="APP_ENV=production requires"):
        Settings(_env_file=None, app_env="production", jwt_secret=jwt_secret)


def test_production_accepts_a_strong_jwt_secret():
    settings = Settings(
        _env_file=None,
        app_env="production",
        jwt_secret=secrets.token_urlsafe(32),
    )
    assert settings.is_production is True


def test_production_rejects_long_repeated_character_jwt_secret():
    with pytest.raises(ValidationError, match="APP_ENV=production requires"):
        Settings(_env_file=None, app_env="production", jwt_secret="A" * 64)


@pytest.mark.parametrize(
    "jwt_secret",
    [
        "abc123" * 8,
        "abcdefghijklmnopqrstuvwxyz0123456789ABCDEFG",
    ],
)
def test_production_rejects_predictable_low_diversity_jwt_secrets(jwt_secret: str):
    with pytest.raises(ValidationError, match="APP_ENV=production requires"):
        Settings(_env_file=None, app_env="production", jwt_secret=jwt_secret)


def test_app_env_environment_variable_enables_production_validation(monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.delenv("JWT_SECRET", raising=False)

    with pytest.raises(ValidationError, match="APP_ENV=production requires"):
        Settings(_env_file=None)


@pytest.mark.parametrize(
    ("database_url", "expected_url"),
    [
        (
            "postgres://user:password@db.example.test:5432/twiggy?sslmode=require",
            "postgresql+psycopg://user:password@db.example.test:5432/twiggy?sslmode=require",
        ),
        (
            "postgresql://user:password@db.example.test/twiggy",
            "postgresql+psycopg://user:password@db.example.test/twiggy",
        ),
        (
            "postgresql+psycopg://user:password@db.example.test/twiggy",
            "postgresql+psycopg://user:password@db.example.test/twiggy",
        ),
    ],
)
def test_postgresql_urls_use_psycopg_driver(database_url: str, expected_url: str):
    settings = Settings(_env_file=None, app_env="development", database_url=database_url)
    assert settings.resolved_database_url == expected_url


def test_sqlite_relative_database_url_remains_supported():
    settings = Settings(_env_file=None, app_env="development", database_url="sqlite:///./twiggy.db")
    assert settings.resolved_database_url == f"sqlite:///{(BACKEND_DIR / 'twiggy.db').as_posix()}"


def _seed_demo_for_environment(tmp_path: Path, monkeypatch, app_env: str) -> tuple[int, int, str | None]:
    (tmp_path / "restaurants.json").write_text(json.dumps([]), encoding="utf-8")
    (tmp_path / "dishes.json").write_text(json.dumps([]), encoding="utf-8")

    engine = create_engine("sqlite://")
    monkeypatch.setattr(seed, "engine", engine)
    monkeypatch.setattr(seed, "settings", _settings(app_env))
    session_factory = sessionmaker(bind=engine)
    try:
        with session_factory() as db:
            summary = seed.seed_database(db, data_dir=tmp_path)
            user_count = db.query(User).count()
            token_count = db.query(ApiToken).count()
        return user_count, token_count, summary["demo_user_email"]
    finally:
        engine.dispose()


def test_production_seeding_does_not_create_demo_user_or_token(tmp_path, monkeypatch):
    user_count, token_count, demo_user_email = _seed_demo_for_environment(
        tmp_path, monkeypatch, "production"
    )

    assert user_count == 0
    assert token_count == 0
    assert demo_user_email is None


def test_development_seeding_still_creates_demo_user_and_token(tmp_path, monkeypatch):
    user_count, token_count, demo_user_email = _seed_demo_for_environment(
        tmp_path, monkeypatch, "development"
    )

    assert user_count == 1
    assert token_count == 1
    assert demo_user_email == "local-demo@example.test"
