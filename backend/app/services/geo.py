"""Distance, city center coordinates, delivery ETA, and pricing helpers."""

from __future__ import annotations

import math

from app.config import settings


CITY_CENTERS: dict[str, tuple[float, float, str]] = {
    "Bengaluru": (12.9716, 77.5946, "Indiranagar, Bengaluru"),
    "Mumbai": (19.0760, 72.8777, "Bandra West, Mumbai"),
    "Delhi": (28.6139, 77.2090, "Connaught Place, Delhi"),
    "Hyderabad": (17.3850, 78.4867, "Banjara Hills, Hyderabad"),
    "Chennai": (13.0827, 80.2707, "T. Nagar, Chennai"),
    "Pune": (18.5204, 73.8567, "Koregaon Park, Pune"),
}


_CITY_ALIASES = {"bangalore": "Bengaluru", "bombay": "Mumbai", "madras": "Chennai"}


def canonical_city(city: str) -> str:
    """The catalogue's spelling of a city, for example "Bombay" is "Mumbai"."""
    name = (city or "").strip()
    return _CITY_ALIASES.get(name.lower(), name.title())


def get_city_defaults(city: str) -> tuple[float, float, str]:
    for key, vals in CITY_CENTERS.items():
        if key == canonical_city(city):
            return vals
    return CITY_CENTERS["Bengaluru"]


def haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Great-circle distance between two GPS coordinates in kilometers."""
    r = 6371.0
    p1 = math.radians(lat1)
    p2 = math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lng2 - lng1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    c = 2 * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1.0 - a)))
    return r * c


def calculate_travel_minutes(rest_lat: float, rest_lng: float, user_lat: float, user_lng: float) -> tuple[float, int]:
    """Return (distance_km, travel_minutes) from restaurant to user location."""
    dist_km = haversine_km(rest_lat, rest_lng, user_lat, user_lng)
    # Clamp extreme cross-city coords softly only for distance realism
    road_km = dist_km * 1.25  # road detour factor
    drive_mins = (road_km / settings.avg_city_speed_kmh) * 60.0
    total_travel = max(4, round(drive_mins + settings.rider_pickup_buffer_minutes))
    return round(dist_km, 2), total_travel


def calculate_eta_minutes(prep_minutes: int, rest_lat: float, rest_lng: float, user_lat: float, user_lng: float) -> dict:
    dist_km, travel_mins = calculate_travel_minutes(rest_lat, rest_lng, user_lat, user_lng)
    return {
        "distance_km": dist_km,
        "prep_minutes": int(prep_minutes),
        "travel_minutes": travel_mins,
        "eta_minutes": int(prep_minutes) + travel_mins,
    }


def calculate_pricing(subtotal: float, distance_km: float) -> dict:
    sub = round(float(subtotal), 2)
    gst = round(sub * settings.gst_rate, 2)
    # Cap delivery fee reasonably for demos
    raw_delivery = settings.base_delivery_fee + (min(distance_km, 15.0) * settings.per_km_delivery_fee)
    delivery_fee = round(min(95.0, max(settings.base_delivery_fee, raw_delivery)), 2) if sub > 0 else 0.0
    total = round(sub + gst + delivery_fee, 2)
    return {
        "subtotal": sub,
        "gst": gst,
        "delivery_fee": delivery_fee,
        "total": total,
    }
