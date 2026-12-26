"""Twiggy Commerce REST API router."""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.auth.security import get_current_user
from app.db.models import AuditLog, User
from app.db.session import get_db
from app.services import commerce

router = APIRouter(prefix="/api/v1", tags=["commerce"])


def _handle(fn):
    try:
        return fn()
    except commerce.CommerceError as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail={"code": exc.code, "message": exc.message, "details": exc.details},
        )


class AddToCartRequest(BaseModel):
    dish_id: str
    quantity: int = Field(default=1, ge=1, le=50)
    replace_cart_if_different_restaurant: bool = False


class UpdateCartItemRequest(BaseModel):
    quantity: int = Field(..., ge=0, le=50)


class PrepareOrderRequest(BaseModel):
    delivery_address: Optional[str] = None
    max_budget: Optional[float] = Field(default=None, gt=0)


class ConfirmOrderRequest(BaseModel):
    confirmation_token: str
    approval_token: Optional[str] = None
    high_value_confirmed: bool = False


class ApproveOrderRequest(BaseModel):
    confirmation_token: str
    high_value_confirmed: bool = False


@router.get("/restaurants")
def list_restaurants(
    city: Optional[str] = None,
    cuisine: Optional[str] = None,
    query: Optional[str] = None,
    open_only: bool = False,
    min_rating: Optional[float] = None,
    max_eta_minutes: Optional[int] = None,
    limit: int = Query(default=60, ge=1, le=120),
    db: Session = Depends(get_db),
):
    items = commerce.search_restaurants(
        db=db,
        city=city,
        cuisine=cuisine,
        query=query,
        open_only=open_only,
        min_rating=min_rating,
        max_eta_minutes=max_eta_minutes,
        limit=limit,
    )
    return {"count": len(items), "restaurants": items}


@router.get("/restaurants/{restaurant_id}/menu")
def restaurant_menu(
    restaurant_id: str,
    veg_type: Optional[str] = None,
    jain_only: bool = False,
    min_spice: Optional[int] = None,
    max_spice: Optional[int] = None,
    max_price: Optional[float] = None,
    exclude_allergens: Optional[str] = None,
    db: Session = Depends(get_db),
):
    excluded = [a.strip() for a in exclude_allergens.split(",") if a.strip()] if exclude_allergens else None
    return _handle(
        lambda: commerce.get_menu(
            db=db,
            restaurant_id=restaurant_id,
            veg_type=veg_type,
            jain_only=jain_only,
            min_spice=min_spice,
            max_spice=max_spice,
            max_price=max_price,
            exclude_allergens=excluded,
        )
    )


@router.get("/dishes/search")
def dishes_search(
    query: Optional[str] = None,
    city: Optional[str] = None,
    cuisine: Optional[str] = None,
    diet: Optional[str] = None,
    min_spice: Optional[int] = None,
    max_spice: Optional[int] = None,
    exclude_allergens: Optional[str] = None,
    max_price: Optional[float] = None,
    max_total_budget: Optional[float] = None,
    max_eta_minutes: Optional[int] = None,
    open_only: bool = True,
    limit: int = Query(default=25, ge=1, le=50),
    db: Session = Depends(get_db),
):
    excluded = [a.strip() for a in exclude_allergens.split(",") if a.strip()] if exclude_allergens else None
    items = commerce.search_dishes(
        db=db,
        query=query,
        city=city,
        cuisine=cuisine,
        diet=diet,
        min_spice=min_spice,
        max_spice=max_spice,
        exclude_allergens=excluded,
        max_price=max_price,
        max_total_budget=max_total_budget,
        max_eta_minutes=max_eta_minutes,
        open_only=open_only,
        respect_user_profile=False,
        limit=limit,
    )
    return {"count": len(items), "dishes": items}


# --- Per-user isolated cart endpoints ---

@router.get("/cart")
def get_cart(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return commerce.serialize_cart(db, user)


@router.post("/cart/items")
def add_cart_item(payload: AddToCartRequest, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return _handle(
        lambda: commerce.add_to_cart(
            db=db,
            user=user,
            dish_id=payload.dish_id,
            quantity=payload.quantity,
            replace_cart_if_different_restaurant=payload.replace_cart_if_different_restaurant,
            source="rest_api",
        )
    )


@router.patch("/cart/items/{dish_id}")
def update_cart_item(
    dish_id: str, payload: UpdateCartItemRequest, user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    return _handle(lambda: commerce.update_cart_item(db=db, user=user, dish_id=dish_id, quantity=payload.quantity))


@router.delete("/cart/items/{dish_id}")
def delete_cart_item(dish_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return _handle(lambda: commerce.remove_from_cart(db=db, user=user, dish_id=dish_id))


@router.delete("/cart")
def clear_user_cart(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return commerce.clear_cart(db=db, user=user)


# --- Explicit-approval order checkout & lifecycle ---

@router.post("/orders/prepare")
def prepare_order(payload: PrepareOrderRequest, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return _handle(
        lambda: commerce.prepare_order(
            db=db,
            user=user,
            delivery_address=payload.delivery_address,
            max_budget=payload.max_budget,
            source="rest_api",
        )
    )


@router.post("/orders/confirm")
def confirm_order(payload: ConfirmOrderRequest, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return _handle(
        lambda: commerce.confirm_order(
            db=db,
            user=user,
            confirmation_token=payload.confirmation_token,
            approval_token=payload.approval_token,
            high_value_confirmed=payload.high_value_confirmed,
            source="rest_api",
        )
    )


@router.post("/orders/approve")
def approve_order(payload: ApproveOrderRequest, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return _handle(
        lambda: commerce.approve_order(
            db=db,
            user=user,
            confirmation_token=payload.confirmation_token,
            high_value_confirmed=payload.high_value_confirmed,
            source="rest_api",
        )
    )


@router.get("/orders")
def list_user_orders(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return {"orders": commerce.list_orders(db=db, user=user)}


@router.get("/orders/{order_id}")
def get_user_order(order_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return _handle(lambda: commerce.get_order(db=db, user=user, order_id=order_id))


@router.post("/orders/{order_id}/advance")
def advance_order(order_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return _handle(lambda: commerce.advance_order_status(db=db, user=user, order_id=order_id))


@router.post("/orders/{order_id}/cancel")
def cancel_order(order_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return _handle(lambda: commerce.cancel_order(db=db, user=user, order_id=order_id))


# --- Security / Guardrail Audit Logs (Bonus visibility) ---

@router.get("/audit-logs")
def get_audit_logs(
    limit: int = Query(default=40, ge=1, le=200),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    rows = (
        db.query(AuditLog)
        .filter((AuditLog.user_id == user.id) | (AuditLog.user_id.is_(None)))
        .order_by(AuditLog.created_at.desc())
        .limit(limit)
        .all()
    )
    return {
        "logs": [
            {
                "id": r.id,
                "event_type": r.event_type,
                "severity": r.severity,
                "source": r.source,
                "message": r.message,
                "details": r.details,
                "created_at": r.created_at.isoformat() if r.created_at else None,
            }
            for r in rows
        ]
    }
