"""Restaurant opening hours, always judged in India time whatever the server's clock is set to."""

from __future__ import annotations

import re
from datetime import datetime, time, timedelta, timezone

from app.config import settings
from app.db.models import Restaurant

INDIA_TIME = timezone(timedelta(hours=5, minutes=30))  # India has one time zone and no daylight saving
_OPEN_HOURS = re.compile(r"^\s*(\d{1,2}):(\d{2})\s*-\s*(\d{1,2}):(\d{2})\s*$")


def india_now() -> datetime:
    return datetime.now(INDIA_TIME)


def within_open_hours(open_hours: str, at: time) -> bool:
    """True from opening time up to, not including, closing time. "18:00-02:00" runs past midnight."""
    match = _OPEN_HOURS.match(open_hours or "")
    if not match:
        return False  # unreadable hours: refusing is safer than ordering from a closed kitchen
    try:
        opens = time(int(match[1]) % 24, int(match[2]))
        closes = time(int(match[3]) % 24, int(match[4]))
    except ValueError:
        return False
    if opens == closes:
        return True  # open all day
    if opens < closes:
        return opens <= at < closes
    return at >= opens or at < closes


def is_open_now(restaurant: Restaurant) -> bool:
    """is_open=false always means closed. Opening hours count only when ENFORCE_OPENING_HOURS is on."""
    if not restaurant.is_open:
        return False
    return not settings.enforce_opening_hours or within_open_hours(restaurant.open_hours, india_now().time())
