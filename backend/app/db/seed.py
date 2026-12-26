"""Idempotent database seeder using the bundled twiggy_genie_v1 dataset.

Preserves exact dataset IDs (R001-R120, D0001-D3000) so automated tests
always match cleanly. It creates no accounts: visitors get their own from POST /api/v1/auth/demo.
"""

from __future__ import annotations

import json
from pathlib import Path

from sqlalchemy import inspect, text
from sqlalchemy.orm import Session

from app.config import DATA_DIR
from app.db.models import AuditLog, Dish, Restaurant
from app.db.session import Base, SessionLocal, engine
from app.guardrails.safety import sanitize_untrusted_text


def _add_missing_columns() -> None:
    """create_all never changes an existing table, so columns added later are added here. No data is touched."""
    if "max_eta_minutes" not in {column["name"] for column in inspect(engine).get_columns("chat_states")}:
        with engine.begin() as connection:
            connection.execute(text("ALTER TABLE chat_states ADD COLUMN max_eta_minutes INTEGER"))


def seed_database(db: Session, data_dir: Path = DATA_DIR) -> dict:
    """Seed restaurants and dishes if not already present."""
    Base.metadata.create_all(bind=engine)
    _add_missing_columns()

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

    return {
        "restaurants_total": db.query(Restaurant).count(),
        "dishes_total": db.query(Dish).count(),
        "seeded_restaurants": seeded_restaurants,
        "seeded_dishes": seeded_dishes,
        "injections_flagged": injections_flagged,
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
