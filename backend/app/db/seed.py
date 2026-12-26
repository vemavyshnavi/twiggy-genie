"""Idempotent database seeder using the bundled twiggy_genie_v1 dataset.

Preserves exact dataset IDs (R001-R120, D0001-D3000) so automated tests
always match cleanly. Also seeds a demo user and optional demo MCP token.
"""

from __future__ import annotations

import json
from pathlib import Path

from sqlalchemy.orm import Session

from app.auth.security import hash_api_token, hash_password
from app.config import DATA_DIR, settings
from app.db.models import ApiToken, AuditLog, Cart, Dish, Restaurant, User
from app.db.session import Base, SessionLocal, engine
from app.guardrails.safety import sanitize_untrusted_text
from app.services.geo import get_city_defaults


def seed_database(db: Session, data_dir: Path = DATA_DIR) -> dict:
    """Seed restaurants, dishes, and demo user if not already present."""
    Base.metadata.create_all(bind=engine)

    rest_count = db.query(Restaurant).count()
    dish_count = db.query(Dish).count()
    seeded_restaurants = 0
    seeded_dishes = 0
    injections_flagged = 0

    if rest_count == 0:
        rest_path = data_dir / "restaurants.json"
        if not rest_path.exists():
            raise FileNotFoundError(f"Dataset file not found: {rest_path}")
        raw_restaurants = json.loads(rest_path.read_text(encoding="utf-8"))

        for r in raw_restaurants:
            san = sanitize_untrusted_text(r.get("description", ""))
            if san.has_injection:
                injections_flagged += 1
                db.add(
                    AuditLog(
                        event_type="prompt_injection_detected",
                        severity="warning",
                        source="dataset_seed",
                        message=f"Neutralized prompt injection in restaurant {r['id']} ({r['name']}).",
                        details={
                            "restaurant_id": r["id"],
                            "restaurant_name": r["name"],
                            "city": r["city"],
                            "findings": san.findings,
                        },
                    )
                )
            db.add(
                Restaurant(
                    id=r["id"],
                    name=r["name"],
                    city=r["city"],
                    cuisine=r["cuisine"],
                    description=r.get("description", ""),
                    sanitized_description=san.sanitized_text,
                    has_injection=san.has_injection,
                    injection_findings=san.findings,
                    lat=float(r["lat"]),
                    lng=float(r["lng"]),
                    rating=float(r["rating"]),
                    open_hours=r.get("open_hours", "10:00-23:00"),
                    is_open=bool(r.get("is_open", True)),
                    price_band=int(r.get("price_band", 2)),
                )
            )
            seeded_restaurants += 1
        db.commit()

    if dish_count == 0:
        dish_path = data_dir / "dishes.json"
        if not dish_path.exists():
            raise FileNotFoundError(f"Dataset file not found: {dish_path}")
        raw_dishes = json.loads(dish_path.read_text(encoding="utf-8"))

        batch = []
        for d in raw_dishes:
            batch.append(
                Dish(
                    id=d["id"],
                    restaurant_id=d["restaurant_id"],
                    name=d["name"],
                    veg_type=d["veg_type"],
                    jain_friendly=bool(d.get("jain_friendly", False)),
                    spice_level=int(d.get("spice_level", 1)),
                    allergens=list(d.get("allergens", [])),
                    price=float(d["price"]),
                    prep_minutes=int(d.get("prep_minutes", 15)),
                    rating=float(d.get("rating", 4.0)),
                )
            )
            seeded_dishes += 1
        db.bulk_save_objects(batch)
        db.commit()

    demo_user = None
    if not settings.is_production:
        # Keep the seeded demo identity local-only.
        demo_user = db.query(User).filter(User.email == settings.demo_user_email).first()
        if not demo_user:
            lat, lng, label = get_city_defaults("Bengaluru")
            demo_user = User(
                email=settings.demo_user_email,
                name="Vyshnavi (Demo)",
                password_hash=hash_password(settings.demo_user_password),
                diet="veg",
                allergens=["peanut"],
                city="Bengaluru",
                address_label=label,
                lat=lat,
                lng=lng,
                max_budget=400.0,
            )
            db.add(demo_user)
            db.commit()
            db.refresh(demo_user)
            db.add(Cart(user_id=demo_user.id))
            db.commit()

        if demo_user and settings.demo_mcp_token:
            tok_hash = hash_api_token(settings.demo_mcp_token)
            existing_tok = db.query(ApiToken).filter(ApiToken.token_hash == tok_hash).first()
            if not existing_tok:
                db.add(
                    ApiToken(
                        user_id=demo_user.id,
                        name="Demo MCP Key (Pre-seeded)",
                        token_prefix=settings.demo_mcp_token[:12],
                        token_hash=tok_hash,
                        is_active=True,
                    )
                )
                db.commit()

    return {
        "restaurants_total": db.query(Restaurant).count(),
        "dishes_total": db.query(Dish).count(),
        "seeded_restaurants": seeded_restaurants,
        "seeded_dishes": seeded_dishes,
        "injections_flagged": injections_flagged,
        "demo_user_email": demo_user.email if demo_user else None,
    }


def main():
    db = SessionLocal()
    try:
        summary = seed_database(db)
        print(f"Seed complete: {summary}")
    finally:
        db.close()


if __name__ == "__main__":
    main()
