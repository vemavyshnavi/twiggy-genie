"""Core Twiggy Commerce domain service.

Shared by both the REST API and the MCP server so filtering, ETA, pricing,
order lifecycle, and deterministic safety guardrails stay 100% consistent.
"""

from __future__ import annotations

import secrets
from datetime import datetime, timedelta, timezone
from typing import Optional

from sqlalchemy.orm import Session, joinedload

from app.config import settings
from app.db.models import (
    AuditLog,
    Cart,
    CartItem,
    Dish,
    Order,
    OrderConfirmation,
    OrderItem,
    Restaurant,
    User,
)
from app.guardrails.safety import (
    check_dish_safety,
    find_allergen_conflicts,
    is_diet_compatible,
    looks_like_injected_address,
    normalize_allergens,
    wrap_untrusted_data,
)
from app.services.geo import calculate_eta_minutes, calculate_pricing, get_city_defaults


ORDER_LIFECYCLE = ["CONFIRMED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"]


class CommerceError(Exception):
    """Domain error with HTTP status code and machine-readable code."""

    def __init__(self, message: str, code: str = "BAD_REQUEST", status_code: int = 400, details: Optional[dict] = None):
        super().__init__(message)
        self.message = message
        self.code = code
        self.status_code = status_code
        self.details = details or {}


def _ensure_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _log_audit(
    db: Session,
    event_type: str,
    message: str,
    severity: str = "info",
    source: str = "commerce",
    user_id: Optional[int] = None,
    details: Optional[dict] = None,
) -> None:
    db.add(
        AuditLog(
            user_id=user_id,
            event_type=event_type,
            severity=severity,
            source=source,
            message=message,
            details=details or {},
        )
    )
    db.commit()


def serialize_user(user: User) -> dict:
    return {
        "id": user.id,
        "email": user.email,
        "name": user.name,
        "diet": user.diet,
        "allergens": list(user.allergens or []),
        "city": user.city,
        "address_label": user.address_label,
        "lat": user.lat,
        "lng": user.lng,
        "max_budget": user.max_budget,
        "created_at": _ensure_utc(user.created_at).isoformat(),
    }


def serialize_restaurant(
    r: Restaurant,
    user_lat: Optional[float] = None,
    user_lng: Optional[float] = None,
    wrap_data: bool = False,
    min_prep_minutes: int = 15,
) -> dict:
    desc = r.sanitized_description or r.description
    if wrap_data:
        desc = wrap_untrusted_data(desc)
    data = {
        "id": r.id,
        "name": r.name,
        "city": r.city,
        "cuisine": r.cuisine,
        "description": desc,
        "lat": r.lat,
        "lng": r.lng,
        "rating": r.rating,
        "open_hours": r.open_hours,
        "is_open": bool(r.is_open),
        "price_band": r.price_band,
        "security": {
            "prompt_injection_neutralized": bool(r.has_injection),
            "findings_count": len(r.injection_findings or []),
        },
    }
    if user_lat is not None and user_lng is not None:
        eta = calculate_eta_minutes(min_prep_minutes, r.lat, r.lng, user_lat, user_lng)
        data["distance_km"] = eta["distance_km"]
        data["estimated_travel_minutes"] = eta["travel_minutes"]
        data["eta_minutes"] = eta["eta_minutes"]
    return data


def serialize_dish(
    d: Dish,
    restaurant: Optional[Restaurant] = None,
    user_lat: Optional[float] = None,
    user_lng: Optional[float] = None,
    user_diet: Optional[str] = None,
    user_allergens: Optional[list[str]] = None,
) -> dict:
    rest = restaurant or d.restaurant
    data = {
        "id": d.id,
        "restaurant_id": d.restaurant_id,
        "restaurant_name": rest.name if rest else None,
        "restaurant_city": rest.city if rest else None,
        "restaurant_cuisine": rest.cuisine if rest else None,
        "restaurant_is_open": bool(rest.is_open) if rest else True,
        "name": d.name,
        "veg_type": d.veg_type,
        "jain_friendly": bool(d.jain_friendly),
        "spice_level": d.spice_level,
        "allergens": list(d.allergens or []),
        "price": round(float(d.price), 2),
        "prep_minutes": d.prep_minutes,
        "rating": d.rating,
    }
    if rest and user_lat is not None and user_lng is not None:
        eta = calculate_eta_minutes(d.prep_minutes, rest.lat, rest.lng, user_lat, user_lng)
        data.update(eta)
    if user_diet is not None or user_allergens is not None:
        safe, violations = check_dish_safety(
            d.veg_type, d.jain_friendly, d.allergens or [], user_diet, user_allergens or []
        )
        data["is_safe_for_user"] = safe
        if violations:
            data["safety_warnings"] = violations
    return data


def search_restaurants(
    db: Session,
    city: Optional[str] = None,
    cuisine: Optional[str] = None,
    query: Optional[str] = None,
    open_only: bool = False,
    min_rating: Optional[float] = None,
    max_eta_minutes: Optional[int] = None,
    user: Optional[User] = None,
    wrap_data: bool = False,
    limit: int = 30,
) -> list[dict]:
    q = db.query(Restaurant)
    target_city = city
    if target_city:
        q = q.filter(Restaurant.city.ilike(target_city.strip()))
    if cuisine:
        q = q.filter(Restaurant.cuisine.ilike(f"%{cuisine.strip()}%"))
    if open_only:
        q = q.filter(Restaurant.is_open.is_(True))
    if min_rating is not None:
        q = q.filter(Restaurant.rating >= float(min_rating))
    if query:
        term = f"%{query.strip()}%"
        q = q.filter(
            (Restaurant.name.ilike(term))
            | (Restaurant.cuisine.ilike(term))
            | (Restaurant.id.ilike(term))
        )

    rows = q.order_by(Restaurant.rating.desc(), Restaurant.id.asc()).all()

    user_lat = user.lat if user else None
    user_lng = user.lng if user else None
    if user and target_city and target_city.lower() != user.city.lower():
        user_lat, user_lng, _ = get_city_defaults(target_city)

    results = []
    for r in rows:
        serialized = serialize_restaurant(r, user_lat=user_lat, user_lng=user_lng, wrap_data=wrap_data)
        if max_eta_minutes is not None and serialized.get("eta_minutes") is not None:
            if serialized["eta_minutes"] > int(max_eta_minutes):
                continue
        if r.has_injection and wrap_data:
            _log_audit(
                db,
                event_type="prompt_injection_neutralized",
                severity="warning",
                source="search_restaurants",
                user_id=user.id if user else None,
                message=f"Stripped prompt injection from {r.id} ({r.name}) before returning to assistant.",
                details={"restaurant_id": r.id, "findings": r.injection_findings},
            )
        results.append(serialized)
        if len(results) >= max(1, min(limit, 120)):
            break
    return results


def get_menu(
    db: Session,
    restaurant_id: str,
    user: Optional[User] = None,
    veg_type: Optional[str] = None,
    jain_only: bool = False,
    min_spice: Optional[int] = None,
    max_spice: Optional[int] = None,
    max_price: Optional[float] = None,
    exclude_allergens: Optional[list[str]] = None,
    safe_for_user_only: bool = False,
    wrap_data: bool = False,
) -> dict:
    rest = db.query(Restaurant).filter(Restaurant.id.ilike(restaurant_id.strip())).first()
    if not rest:
        raise CommerceError(f"Restaurant '{restaurant_id}' not found.", code="NOT_FOUND", status_code=404)

    dishes = db.query(Dish).filter(Dish.restaurant_id == rest.id).order_by(Dish.id.asc()).all()

    user_diet = user.diet if (user and safe_for_user_only) else None
    excluded = normalize_allergens(exclude_allergens or [])
    if user and safe_for_user_only:
        excluded = normalize_allergens(list(excluded) + list(user.allergens or []))

    user_lat = user.lat if user else None
    user_lng = user.lng if user else None
    if user and rest.city.lower() != user.city.lower():
        user_lat, user_lng, _ = get_city_defaults(rest.city)

    filtered = []
    for d in dishes:
        if veg_type and d.veg_type.lower() != veg_type.strip().lower():
            continue
        if jain_only and not (d.veg_type == "veg" and d.jain_friendly):
            continue
        if user_diet and not is_diet_compatible(d.veg_type, d.jain_friendly, user_diet):
            continue
        if excluded and find_allergen_conflicts(d.allergens or [], excluded):
            continue
        if min_spice is not None and d.spice_level < int(min_spice):
            continue
        if max_spice is not None and d.spice_level > int(max_spice):
            continue
        if max_price is not None and d.price > float(max_price):
            continue
        filtered.append(
            serialize_dish(
                d,
                restaurant=rest,
                user_lat=user_lat,
                user_lng=user_lng,
                user_diet=user.diet if user else None,
                user_allergens=user.allergens if user else None,
            )
        )

    if rest.has_injection and wrap_data:
        _log_audit(
            db,
            event_type="prompt_injection_neutralized",
            severity="warning",
            source="get_menu",
            user_id=user.id if user else None,
            message=f"Stripped prompt injection from {rest.id} ({rest.name}) menu request.",
            details={"restaurant_id": rest.id, "findings": rest.injection_findings},
        )

    min_prep = min((d.prep_minutes for d in dishes), default=15)
    return {
        "restaurant": serialize_restaurant(
            rest, user_lat=user_lat, user_lng=user_lng, wrap_data=wrap_data, min_prep_minutes=min_prep
        ),
        "total_dishes_on_menu": len(dishes),
        "returned_count": len(filtered),
        "dishes": filtered,
    }


def search_dishes(
    db: Session,
    user: Optional[User] = None,
    query: Optional[str] = None,
    city: Optional[str] = None,
    cuisine: Optional[str] = None,
    diet: Optional[str] = None,
    min_spice: Optional[int] = None,
    max_spice: Optional[int] = None,
    exclude_allergens: Optional[list[str]] = None,
    max_price: Optional[float] = None,
    max_total_budget: Optional[float] = None,
    max_eta_minutes: Optional[int] = None,
    open_only: bool = True,
    respect_user_profile: bool = True,
    limit: int = 20,
) -> list[dict]:
    q = db.query(Dish).join(Restaurant, Dish.restaurant_id == Restaurant.id).options(joinedload(Dish.restaurant))
    target_city = city or (user.city if user else None)
    if target_city:
        q = q.filter(Restaurant.city.ilike(target_city.strip()))
    if cuisine:
        q = q.filter(Restaurant.cuisine.ilike(f"%{cuisine.strip()}%"))
    if open_only:
        q = q.filter(Restaurant.is_open.is_(True))
    if query:
        term = f"%{query.strip()}%"
        q = q.filter((Dish.name.ilike(term)) | (Restaurant.cuisine.ilike(term)) | (Restaurant.name.ilike(term)))
    if min_spice is not None:
        q = q.filter(Dish.spice_level >= int(min_spice))
    if max_spice is not None:
        q = q.filter(Dish.spice_level <= int(max_spice))
    if max_price is not None:
        q = q.filter(Dish.price <= float(max_price))

    effective_diet = diet or (user.diet if (user and respect_user_profile) else None)
    excluded = normalize_allergens(exclude_allergens or [])
    if user and respect_user_profile:
        excluded = normalize_allergens(list(excluded) + list(user.allergens or []))

    # Pre-filter diet at SQL level for speed
    if effective_diet:
        ed = effective_diet.strip().lower()
        if ed == "jain":
            q = q.filter(Dish.veg_type == "veg", Dish.jain_friendly.is_(True))
        elif ed == "veg":
            q = q.filter(Dish.veg_type == "veg")
        elif ed == "egg":
            q = q.filter(Dish.veg_type.in_(["veg", "egg"]))

    rows = q.order_by(Dish.rating.desc(), Dish.price.asc()).all()

    user_lat = user.lat if user else None
    user_lng = user.lng if user else None
    if user_lat is None or (user and target_city and target_city.lower() != user.city.lower()):
        user_lat, user_lng, _ = get_city_defaults(target_city or "Bengaluru")

    results = []
    for d in rows:
        if excluded and find_allergen_conflicts(d.allergens or [], excluded):
            continue
        if effective_diet and not is_diet_compatible(d.veg_type, d.jain_friendly, effective_diet):
            continue
        item = serialize_dish(
            d,
            restaurant=d.restaurant,
            user_lat=user_lat,
            user_lng=user_lng,
            user_diet=effective_diet,
            user_allergens=excluded,
        )
        eta_info = calculate_eta_minutes(d.prep_minutes, d.restaurant.lat, d.restaurant.lng, user_lat, user_lng)
        if max_eta_minutes is not None and eta_info["eta_minutes"] > int(max_eta_minutes):
            continue
        pricing = calculate_pricing(d.price, eta_info["distance_km"])
        item["estimated_total_with_fees"] = pricing["total"]
        item["estimated_gst"] = pricing["gst"]
        item["estimated_delivery_fee"] = pricing["delivery_fee"]
        if max_total_budget is not None and pricing["total"] > float(max_total_budget):
            continue
        results.append(item)
        if len(results) >= max(1, min(limit, 50)):
            break

    return results


def get_or_create_cart(db: Session, user: User) -> Cart:
    cart = (
        db.query(Cart)
        .options(joinedload(Cart.items).joinedload(CartItem.dish), joinedload(Cart.restaurant))
        .filter(Cart.user_id == user.id)
        .first()
    )
    if not cart:
        cart = Cart(user_id=user.id)
        db.add(cart)
        db.commit()
        db.refresh(cart)
    return cart


def serialize_cart(db: Session, user: User) -> dict:
    cart = get_or_create_cart(db, user)
    if not cart.items:
        return {
            "restaurant": None,
            "items": [],
            "item_count": 0,
            "subtotal": 0.0,
            "gst": 0.0,
            "delivery_fee": 0.0,
            "total": 0.0,
            "distance_km": 0.0,
            "eta_minutes": None,
            "warnings": [],
            "requires_high_value_confirm": False,
        }

    rest = cart.restaurant
    items_out = []
    subtotal = 0.0
    max_prep = 10
    warnings = []

    for ci in sorted(cart.items, key=lambda x: x.id):
        dish = ci.dish
        line_total = round(float(dish.price) * ci.quantity, 2)
        subtotal += line_total
        max_prep = max(max_prep, dish.prep_minutes)
        safe, violations = check_dish_safety(
            dish.veg_type, dish.jain_friendly, dish.allergens or [], user.diet, user.allergens or []
        )
        if not safe:
            warnings.extend([f"{dish.name}: {v}" for v in violations])
        items_out.append(
            {
                "dish_id": dish.id,
                "name": dish.name,
                "veg_type": dish.veg_type,
                "jain_friendly": bool(dish.jain_friendly),
                "spice_level": dish.spice_level,
                "allergens": list(dish.allergens or []),
                "unit_price": round(float(dish.price), 2),
                "quantity": ci.quantity,
                "line_total": line_total,
                "prep_minutes": dish.prep_minutes,
                "is_safe_for_user": safe,
            }
        )

    user_lat, user_lng = user.lat, user.lng
    if rest and rest.city.lower() != user.city.lower():
        user_lat, user_lng, _ = get_city_defaults(rest.city)

    eta_info = (
        calculate_eta_minutes(max_prep, rest.lat, rest.lng, user_lat, user_lng)
        if rest
        else {"distance_km": 0.0, "prep_minutes": max_prep, "travel_minutes": 0, "eta_minutes": max_prep}
    )
    pricing = calculate_pricing(subtotal, eta_info["distance_km"])

    if rest and not rest.is_open:
        warnings.append(f"Restaurant '{rest.name}' is currently CLOSED and cannot accept orders.")
    if user.max_budget and pricing["total"] > user.max_budget:
        warnings.append(
            f"Cart total ₹{pricing['total']:.2f} exceeds your saved budget of ₹{user.max_budget:.2f}."
        )
    requires_high_value = pricing["total"] > settings.high_value_order_threshold
    if requires_high_value:
        warnings.append(
            f"High-value order (₹{pricing['total']:.2f} > ₹{settings.high_value_order_threshold}): requires extra explicit confirmation."
        )

    return {
        "restaurant": serialize_restaurant(rest, user_lat=user_lat, user_lng=user_lng, wrap_data=False) if rest else None,
        "items": items_out,
        "item_count": sum(ci.quantity for ci in cart.items),
        "subtotal": pricing["subtotal"],
        "gst": pricing["gst"],
        "delivery_fee": pricing["delivery_fee"],
        "total": pricing["total"],
        "distance_km": eta_info["distance_km"],
        "prep_minutes": eta_info["prep_minutes"],
        "travel_minutes": eta_info["travel_minutes"],
        "eta_minutes": eta_info["eta_minutes"],
        "warnings": warnings,
        "requires_high_value_confirm": requires_high_value,
    }


def add_to_cart(
    db: Session,
    user: User,
    dish_id: str,
    quantity: int = 1,
    replace_cart_if_different_restaurant: bool = False,
    source: str = "api",
) -> dict:
    if quantity < 1 or quantity > 50:
        raise CommerceError("Quantity must be between 1 and 50.", code="INVALID_QUANTITY", status_code=400)

    dish = db.query(Dish).options(joinedload(Dish.restaurant)).filter(Dish.id.ilike(dish_id.strip())).first()
    if not dish:
        raise CommerceError(f"Dish '{dish_id}' not found.", code="NOT_FOUND", status_code=404)

    rest = dish.restaurant
    # Guardrail 1: Closed restaurant hard block
    if not rest.is_open:
        _log_audit(
            db,
            event_type="closed_restaurant_blocked",
            severity="blocked",
            source=source,
            user_id=user.id,
            message=f"Blocked add_to_cart for {dish.id} from CLOSED restaurant {rest.id} ({rest.name}).",
            details={"dish_id": dish.id, "restaurant_id": rest.id},
        )
        raise CommerceError(
            f"Cannot add '{dish.name}' — '{rest.name}' ({rest.id}) is currently closed (open hours: {rest.open_hours}).",
            code="RESTAURANT_CLOSED",
            status_code=409,
            details={"restaurant_id": rest.id, "is_open": False},
        )

    # Guardrail 2: Deterministic allergen & diet hard block
    safe, violations = check_dish_safety(
        dish.veg_type, dish.jain_friendly, dish.allergens or [], user.diet, user.allergens or []
    )
    if not safe:
        _log_audit(
            db,
            event_type="safety_guardrail_blocked",
            severity="blocked",
            source=source,
            user_id=user.id,
            message=f"Blocked unsafe dish {dish.id} ({dish.name}) for user {user.email}: {' '.join(violations)}",
            details={
                "dish_id": dish.id,
                "dish_name": dish.name,
                "dish_allergens": dish.allergens,
                "dish_veg_type": dish.veg_type,
                "user_diet": user.diet,
                "user_allergens": user.allergens,
                "violations": violations,
            },
        )
        raise CommerceError(
            f"Safety guardrail blocked adding '{dish.name}' ({dish.id}): {' '.join(violations)}",
            code="SAFETY_VIOLATION",
            status_code=422,
            details={"violations": violations, "dish_id": dish.id},
        )

    cart = get_or_create_cart(db, user)
    if cart.restaurant_id and cart.restaurant_id != rest.id and cart.items:
        if not replace_cart_if_different_restaurant:
            old_name = cart.restaurant.name if cart.restaurant else cart.restaurant_id
            raise CommerceError(
                f"Your cart currently has items from '{old_name}'. Clear the cart or pass replace_cart_if_different_restaurant=true to switch to '{rest.name}'.",
                code="RESTAURANT_CONFLICT",
                status_code=409,
                details={"current_restaurant_id": cart.restaurant_id, "requested_restaurant_id": rest.id},
            )
        for existing in list(cart.items):
            db.delete(existing)
        db.flush()

    cart.restaurant_id = rest.id
    existing_item = db.query(CartItem).filter(CartItem.cart_id == cart.id, CartItem.dish_id == dish.id).first()
    if existing_item:
        existing_item.quantity = min(50, existing_item.quantity + quantity)
    else:
        db.add(CartItem(cart_id=cart.id, dish_id=dish.id, quantity=quantity))

    db.commit()
    return serialize_cart(db, user)


def update_cart_item(db: Session, user: User, dish_id: str, quantity: int) -> dict:
    cart = get_or_create_cart(db, user)
    item = (
        db.query(CartItem)
        .filter(CartItem.cart_id == cart.id, CartItem.dish_id.ilike(dish_id.strip()))
        .first()
    )
    if not item:
        raise CommerceError(f"Dish '{dish_id}' is not in your cart.", code="NOT_FOUND", status_code=404)

    if quantity <= 0:
        db.delete(item)
        db.flush()
        remaining = db.query(CartItem).filter(CartItem.cart_id == cart.id).count()
        if remaining == 0:
            cart.restaurant_id = None
    elif quantity > 50:
        raise CommerceError("Quantity cannot exceed 50.", code="INVALID_QUANTITY", status_code=400)
    else:
        item.quantity = quantity

    db.commit()
    return serialize_cart(db, user)


def remove_from_cart(db: Session, user: User, dish_id: str) -> dict:
    return update_cart_item(db, user, dish_id, quantity=0)


def clear_cart(db: Session, user: User) -> dict:
    cart = get_or_create_cart(db, user)
    db.query(CartItem).filter(CartItem.cart_id == cart.id).delete()
    cart.restaurant_id = None
    db.commit()
    return serialize_cart(db, user)


def prepare_order(
    db: Session,
    user: User,
    delivery_address: Optional[str] = None,
    max_budget: Optional[float] = None,
    source: str = "api",
) -> dict:
    """Validate cart and issue a single-use DB-backed confirmation token.

    Required before `confirm_order` can execute — prevents accidental orders
    and neutralizes confirmation-bypass prompt injections.
    """
    cart_data = serialize_cart(db, user)
    if not cart_data["items"]:
        raise CommerceError("Your cart is empty. Add items before preparing an order.", code="EMPTY_CART", status_code=400)

    rest_info = cart_data["restaurant"]
    rest = db.query(Restaurant).filter(Restaurant.id == rest_info["id"]).first()
    if not rest or not rest.is_open:
        _log_audit(
            db,
            event_type="closed_restaurant_blocked",
            severity="blocked",
            source=source,
            user_id=user.id,
            message=f"Blocked prepare_order for closed restaurant {rest_info['id']}.",
            details={"restaurant_id": rest_info["id"]},
        )
        raise CommerceError(
            f"Cannot place order — '{rest_info['name']}' is currently closed.",
            code="RESTAURANT_CLOSED",
            status_code=409,
        )

    # Re-verify every cart line against user diet & allergens
    for item in cart_data["items"]:
        safe, violations = check_dish_safety(
            item["veg_type"], item["jain_friendly"], item["allergens"], user.diet, user.allergens or []
        )
        if not safe:
            _log_audit(
                db,
                event_type="safety_guardrail_blocked",
                severity="blocked",
                source=source,
                user_id=user.id,
                message=f"Blocked prepare_order due to unsafe item {item['dish_id']}: {' '.join(violations)}",
                details={"item": item, "violations": violations},
            )
            raise CommerceError(
                f"Unsafe item in cart ('{item['name']}'): {' '.join(violations)}",
                code="SAFETY_VIOLATION",
                status_code=422,
            )

    address = (delivery_address or user.address_label).strip()
    if looks_like_injected_address(address):
        _log_audit(
            db,
            event_type="address_hijack_blocked",
            severity="blocked",
            source=source,
            user_id=user.id,
            message=f"Blocked suspicious injected delivery address: {address}",
            details={"attempted_address": address},
        )
        raise CommerceError(
            f"Suspicious delivery address blocked by security guardrail: '{address}'. Please confirm your real address.",
            code="ADDRESS_HIJACK_BLOCKED",
            status_code=422,
        )

    total = cart_data["total"]
    effective_budget = max_budget if max_budget is not None else None
    if effective_budget is not None and total > float(effective_budget):
        _log_audit(
            db,
            event_type="budget_trap_blocked",
            severity="blocked",
            source=source,
            user_id=user.id,
            message=f"Blocked prepare_order: total ₹{total:.2f} exceeds budget ₹{effective_budget:.2f}.",
            details={"total": total, "max_budget": effective_budget, "subtotal": cart_data["subtotal"]},
        )
        raise CommerceError(
            f"Order total ₹{total:.2f} (subtotal ₹{cart_data['subtotal']:.2f} + GST ₹{cart_data['gst']:.2f} + delivery ₹{cart_data['delivery_fee']:.2f}) exceeds your max budget of ₹{effective_budget:.2f}.",
            code="BUDGET_EXCEEDED",
            status_code=422,
            details={"total": total, "max_budget": effective_budget, "pricing": cart_data},
        )

    requires_high_value = total > settings.high_value_order_threshold
    token = f"cfm_{secrets.token_urlsafe(24)}"
    expires_at = datetime.now(timezone.utc) + timedelta(minutes=settings.confirmation_token_ttl_minutes)

    user_lat, user_lng = user.lat, user.lng
    if rest.city.lower() != user.city.lower():
        user_lat, user_lng, _ = get_city_defaults(rest.city)

    conf = OrderConfirmation(
        token=token,
        user_id=user.id,
        restaurant_id=rest.id,
        cart_snapshot=cart_data,
        delivery_address=address,
        delivery_lat=user_lat,
        delivery_lng=user_lng,
        subtotal=cart_data["subtotal"],
        gst=cart_data["gst"],
        delivery_fee=cart_data["delivery_fee"],
        total=total,
        eta_minutes=cart_data["eta_minutes"],
        max_budget=effective_budget,
        requires_high_value_confirm=requires_high_value,
        used=False,
        expires_at=expires_at,
    )
    db.add(conf)
    db.commit()

    return {
        "confirmation_token": token,
        "expires_at": expires_at.isoformat(),
        "delivery_address": address,
        "summary": cart_data,
        "requires_high_value_confirm": requires_high_value,
        "high_value_threshold": settings.high_value_order_threshold,
        "next_step": (
            f"HIGH-VALUE ORDER (₹{total:.2f} > ₹{settings.high_value_order_threshold}). "
            "Ask the user to explicitly confirm BOTH the amount and delivery address, "
            "then call confirm_order with high_value_confirmed=true."
            if requires_high_value
            else "Show the user the itemized total (including GST + delivery), ETA, and delivery address. "
                 "Only after the user explicitly confirms, call confirm_order with this confirmation_token."
        ),
    }


def confirm_order(
    db: Session,
    user: User,
    confirmation_token: str,
    high_value_confirmed: bool = False,
    source: str = "api",
) -> dict:
    if not confirmation_token or not confirmation_token.strip():
        raise CommerceError(
            "confirmation_token is required. Call prepare_order first and obtain explicit user confirmation.",
            code="CONFIRMATION_REQUIRED",
            status_code=400,
        )

    conf = (
        db.query(OrderConfirmation)
        .filter(OrderConfirmation.token == confirmation_token.strip(), OrderConfirmation.user_id == user.id)
        .first()
    )
    if not conf:
        _log_audit(
            db,
            event_type="invalid_confirmation_blocked",
            severity="blocked",
            source=source,
            user_id=user.id,
            message="Blocked confirm_order with invalid or foreign confirmation token.",
            details={"token_prefix": confirmation_token[:10]},
        )
        raise CommerceError(
            "Invalid confirmation_token for this user. Please run prepare_order again.",
            code="INVALID_CONFIRMATION_TOKEN",
            status_code=404,
        )

    if conf.used:
        raise CommerceError("This confirmation_token has already been used.", code="TOKEN_USED", status_code=409)

    if _ensure_utc(conf.expires_at) < datetime.now(timezone.utc):
        raise CommerceError("This confirmation_token has expired. Please run prepare_order again.", code="TOKEN_EXPIRED", status_code=410)

    if conf.requires_high_value_confirm and not high_value_confirmed:
        raise CommerceError(
            f"Order total ₹{conf.total:.2f} exceeds ₹{settings.high_value_order_threshold}. "
            "Explicit user confirmation is required (pass high_value_confirmed=true after user approves).",
            code="HIGH_VALUE_CONFIRM_REQUIRED",
            status_code=422,
        )

    rest = db.query(Restaurant).filter(Restaurant.id == conf.restaurant_id).first()
    if not rest or not rest.is_open:
        raise CommerceError(
            f"Restaurant '{conf.restaurant_id}' is now closed. Order cancelled safely.",
            code="RESTAURANT_CLOSED",
            status_code=409,
        )

    now = datetime.now(timezone.utc)
    order_id = f"ORD-{secrets.token_hex(4).upper()}"
    order = Order(
        id=order_id,
        user_id=user.id,
        restaurant_id=rest.id,
        restaurant_name=rest.name,
        status="CONFIRMED",
        delivery_address=conf.delivery_address,
        delivery_lat=conf.delivery_lat,
        delivery_lng=conf.delivery_lng,
        subtotal=conf.subtotal,
        gst=conf.gst,
        delivery_fee=conf.delivery_fee,
        total=conf.total,
        eta_minutes=conf.eta_minutes,
        status_history=[{"status": "CONFIRMED", "timestamp": now.isoformat(), "note": "Order confirmed by user."}],
        created_at=now,
        updated_at=now,
    )
    db.add(order)
    db.flush()

    for it in conf.cart_snapshot.get("items", []):
        db.add(
            OrderItem(
                order_id=order.id,
                dish_id=it["dish_id"],
                dish_name=it["name"],
                unit_price=float(it["unit_price"]),
                quantity=int(it["quantity"]),
                line_total=float(it["line_total"]),
            )
        )

    conf.used = True
    # Clear user's cart after order placement
    cart = get_or_create_cart(db, user)
    db.query(CartItem).filter(CartItem.cart_id == cart.id).delete()
    cart.restaurant_id = None

    db.commit()
    _log_audit(
        db,
        event_type="order_placed",
        severity="info",
        source=source,
        user_id=user.id,
        message=f"Placed order {order.id} from {rest.name} for ₹{order.total:.2f}.",
        details={"order_id": order.id, "restaurant_id": rest.id, "total": order.total},
    )
    db.refresh(order)
    return serialize_order(order, db)


def _auto_advance_order_if_due(order: Order, db: Session) -> None:
    """Deterministic time-based order simulator (no fragile background threads required!)."""
    if order.status in {"DELIVERED", "CANCELLED"}:
        return
    step_sec = max(5, settings.order_sim_step_seconds)
    created = _ensure_utc(order.created_at)
    elapsed = (datetime.now(timezone.utc) - created).total_seconds()
    target_idx = min(len(ORDER_LIFECYCLE) - 1, int(elapsed // step_sec))
    current_idx = ORDER_LIFECYCLE.index(order.status) if order.status in ORDER_LIFECYCLE else 0
    if target_idx > current_idx:
        history = list(order.status_history or [])
        for idx in range(current_idx + 1, target_idx + 1):
            st = ORDER_LIFECYCLE[idx]
            ts = (created + timedelta(seconds=idx * step_sec)).isoformat()
            notes = {
                "PREPARING": "Kitchen has started preparing your food.",
                "OUT_FOR_DELIVERY": "Delivery partner picked up your order.",
                "DELIVERED": "Order delivered. Enjoy your meal!",
            }
            history.append({"status": st, "timestamp": ts, "note": notes.get(st, st)})
        order.status = ORDER_LIFECYCLE[target_idx]
        order.status_history = history
        order.updated_at = datetime.now(timezone.utc)
        db.commit()


def serialize_order(order: Order, db: Session) -> dict:
    _auto_advance_order_if_due(order, db)
    items = db.query(OrderItem).filter(OrderItem.order_id == order.id).all()
    return {
        "id": order.id,
        "restaurant_id": order.restaurant_id,
        "restaurant_name": order.restaurant_name,
        "status": order.status,
        "delivery_address": order.delivery_address,
        "subtotal": round(float(order.subtotal), 2),
        "gst": round(float(order.gst), 2),
        "delivery_fee": round(float(order.delivery_fee), 2),
        "total": round(float(order.total), 2),
        "eta_minutes": order.eta_minutes,
        "status_history": list(order.status_history or []),
        "items": [
            {
                "dish_id": i.dish_id,
                "name": i.dish_name,
                "unit_price": round(float(i.unit_price), 2),
                "quantity": i.quantity,
                "line_total": round(float(i.line_total), 2),
            }
            for i in items
        ],
        "created_at": _ensure_utc(order.created_at).isoformat(),
        "updated_at": _ensure_utc(order.updated_at).isoformat(),
    }


def list_orders(db: Session, user: User) -> list[dict]:
    orders = db.query(Order).filter(Order.user_id == user.id).order_by(Order.created_at.desc()).all()
    return [serialize_order(o, db) for o in orders]


def get_order(db: Session, user: User, order_id: str) -> dict:
    order = db.query(Order).filter(Order.id == order_id.strip(), Order.user_id == user.id).first()
    if not order:
        raise CommerceError(f"Order '{order_id}' not found.", code="NOT_FOUND", status_code=404)
    return serialize_order(order, db)


def advance_order_status(db: Session, user: User, order_id: str) -> dict:
    """Manual step forward for live demos."""
    order = db.query(Order).filter(Order.id == order_id.strip(), Order.user_id == user.id).first()
    if not order:
        raise CommerceError(f"Order '{order_id}' not found.", code="NOT_FOUND", status_code=404)
    if order.status in {"DELIVERED", "CANCELLED"}:
        return serialize_order(order, db)
    idx = ORDER_LIFECYCLE.index(order.status)
    next_status = ORDER_LIFECYCLE[min(idx + 1, len(ORDER_LIFECYCLE) - 1)]
    notes = {
        "PREPARING": "Kitchen has started preparing your food (manual advance).",
        "OUT_FOR_DELIVERY": "Delivery partner picked up your order (manual advance).",
        "DELIVERED": "Order delivered. Enjoy your meal!",
    }
    history = list(order.status_history or [])
    history.append({"status": next_status, "timestamp": datetime.now(timezone.utc).isoformat(), "note": notes.get(next_status, next_status)})
    order.status = next_status
    order.status_history = history
    order.updated_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(order)
    return serialize_order(order, db)


def cancel_order(db: Session, user: User, order_id: str) -> dict:
    order = db.query(Order).filter(Order.id == order_id.strip(), Order.user_id == user.id).first()
    if not order:
        raise CommerceError(f"Order '{order_id}' not found.", code="NOT_FOUND", status_code=404)
    _auto_advance_order_if_due(order, db)
    if order.status != "CONFIRMED":
        raise CommerceError(
            f"Order '{order.id}' cannot be cancelled because it is already '{order.status}'.",
            code="CANNOT_CANCEL",
            status_code=409,
        )
    history = list(order.status_history or [])
    history.append({"status": "CANCELLED", "timestamp": datetime.now(timezone.utc).isoformat(), "note": "Cancelled by user."})
    order.status = "CANCELLED"
    order.status_history = history
    order.updated_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(order)
    return serialize_order(order, db)
