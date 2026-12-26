"""Plain-code reading of the few chat messages that decide money or safety.

The model never makes these decisions. Anything not clearly recognised here counts as "not a yes".
"""

from __future__ import annotations

import re
from typing import Literal, Optional

Answer = Literal["yes", "no", "unclear"]

_YES = r"(?:(?:yes|yeah|yep|yup|haan|ji haan|haan ji)(?: yes)?)"
_ORDER_ACTION = (
    r"(?:go ahead|proceed|(?:i )?(?:confirm|approve)(?: it| (?:the |this |my )?order)?|confirmed|approved"
    r"|(?:place|order) it|place (?:the |this |my )?order)"
)
_PROFILE_ACTION = r"(?:go ahead|(?:i )?confirm(?: it)?|confirmed|(?:change|update|save) it)"
_REPLACE_ACTION = r"(?:go ahead|(?:i )?confirm(?: it)?|confirmed|(?:replace|switch|change) it|(?:replace|switch) (?:the |my )?cart)"
_ACTIONS = {"order": _ORDER_ACTION, "profile": _PROFILE_ACTION, "replace": _REPLACE_ACTION}
_POLITE = r"(?: (?:please|now|thanks|thank you))*"
_NO = r"(?:no|nope|nah|nahi|no thanks|no thank you|cancel|cancel it|stop|don't|do not|not now|don't (?:place|order|change) it)"
_UNCLEAR = r"(?:ok|okay|k|sure|fine|good|great|cool|hmm|alright|all right)"


def read_answer(message: str, about: Literal["order", "profile", "replace"]) -> Optional[Answer]:
    """Read a reply to "place this order?", "change your profile?" or "replace your cart?". None means it is about something else."""
    if "?" in message:
        return None
    text = re.sub(r"[^\w\s']", " ", message.lower().replace("’", "'"))
    text = re.sub(r"\s+", " ", text).strip()
    action = _ACTIONS[about]
    if re.fullmatch(rf"(?:please )?(?:{_YES}(?: (?:please |and )?{action})?|{action}){_POLITE}", text):
        return "yes"
    if re.fullmatch(rf"{_NO}{_POLITE}", text):
        return "no"
    if re.fullmatch(rf"{_UNCLEAR}{_POLITE}", text):
        return "unclear"
    return None


_REMOVING = re.compile(
    r"\b(?:clear|empty|remove|delete|discard|start (?:over|again|fresh)|get rid|take (?:it |that |the \w+ )?(?:out|off)"
    r"|hata|hatao|khali)\b"
)


def asks_to_remove(message: str) -> bool:
    """True if the user's own words ask to take something out of the cart."""
    return bool(_REMOVING.search(message.lower().replace("’", "'")))


_NOT_MONEY = (
    r"(?!\s*-?\s*(?:mins?\b|minutes?\b|hours?\b|hrs?\b|kms?\b|kilomet|calories\b|kcal\b|items?\b|dishes\b"
    r"|plates?\b|people\b|persons?\b|pieces?\b|pcs\b|stars?\b|%))"
)
_NOT_PER_ITEM = r"(?!\s*(?:/-)?\s*(?:rs\.?|rupees|inr)?\s*(?:each\b|per\b|a plate\b|apiece\b))"
_AMOUNT = (
    r"(?P<currency>₹|rs\.?|inr|rupees)?\s*(?P<number>\d[\d,]*(?:\.\d+)?)(?![\d,.]*\d)\s*(?P<k>k\b)?(?!k\b)"
    + _NOT_MONEY
    + _NOT_PER_ITEM
    + r"(?P<currency_after>\s*(?:/-|rs\b|rupees\b|inr\b))?"
)
_LIMIT_BEFORE = (
    r"\b(?:under|below|less than|within|up ?to|max(?:imum)?|at most|(?:not|no) more than"
    r"|budget(?: (?:is|of|to|now|only|about|around))*)\s*:?\s*"
)
_LIMIT_AFTER = r"\s*(?:ka |total |rupees )?(?:budget|max(?:imum)?|or less|tak|se kam|ke andar)\b"
_BUDGET = [re.compile(_LIMIT_BEFORE + _AMOUNT), re.compile(_AMOUNT + _LIMIT_AFTER)]
_NO_BUDGET = re.compile(
    r"\b(?:no|ignore|forget|remove|drop|clear)\b(?: \w+){0,3} budget\b|\bno (?:price |spending )?limit\b"
    r"|\bbudget (?:does not|doesn't) matter\b|\b(?:relax|raise|increase) (?:the |my )?budget\b"
)
_NO_LIMITS = re.compile(r"\b(?:no|ignore|forget|remove|drop|clear|relax)\b(?: (?:both|all|the|my|those|these|any)){0,3} limits\b")
_SMALLEST_PLAIN_BUDGET = 50  # "under 30" without a currency is more likely minutes than rupees


def read_budget(message: str) -> Optional[float]:
    """Total budget in rupees stated in a chat message. 0 means "no budget"; None means not mentioned."""
    text = message.lower().replace("’", "'")
    found = []
    # "₹300, 30 minutes": next to a delivery time, an amount in rupees is a limit too.
    patterns = _BUDGET + ([_PLAIN_AMOUNT] if _PLAIN_TIME.search(text) else [])
    for pattern in patterns:
        for match in pattern.finditer(text):
            if pattern is _PLAIN_AMOUNT and not (match["currency"] or match["currency_after"]):
                continue
            amount = float(match["number"].replace(",", "")) * (1000 if match["k"] else 1)
            if amount >= _SMALLEST_PLAIN_BUDGET or (amount > 0 and (match["currency"] or match["currency_after"])):
                found.append((match.end(), amount))
    if found:
        return max(found)[1]  # the last one stated wins: "under 500, no, under 400"
    return 0.0 if _NO_BUDGET.search(text) or _NO_LIMITS.search(text) else None


_ONE_TIME = r"(?:\d{1,3}(?:\.\d)?|half an|an|one|two)"
_TIME = (
    rf"(?:\d{{1,3}}\s*(?:-|–|to)\s*)?(?P<number>{_ONE_TIME})\s*-?\s*"
    r"(?P<unit>m|mins?|minutes?|h|hrs?|hours?)\b(?!\s*(?:ago|walk|drive))"
)
_TIME_BEFORE = (
    r"\b(?:in|under|below|less than|within|up ?to|by|max(?:imum)?|at most|(?:not|no) more than|allow|accept|wait"
    r"|make it|(?:relax|raise|increase|change|extend)(?: \w+){0,4} to|time(?: limit)?(?: is| of)?)"
    r"\s*:?\s*(?:about |around |the next )?"
)
_TIME_AFTER = (
    r"\s*(?:or less|or faster|max(?:imum)?|delivery|limit|tak|se kam|ke andar|mein|me"
    r"|(?:is |are )?(?:fine|ok|okay|works|good))\b"
)
_TIME_LIMIT = [
    re.compile(_TIME_BEFORE + _TIME),
    re.compile(r"(?<![\w.])" + _TIME + _TIME_AFTER),
    re.compile(r"^\W*" + _TIME + r"\W*$"),  # a bare "40 minutes" answers "which limit should I relax?"
]
_PLAIN_TIME = re.compile(r"(?<![\w.])" + _TIME)
_PLAIN_AMOUNT = re.compile(_AMOUNT)
_NO_TIME_LIMIT = re.compile(
    r"\b(?:no|ignore|forget|remove|drop|clear|relax)\b(?: \w+){0,3} (?:time|eta)\b|\bno (?:rush|hurry)\b"
    r"|\btime (?:does not|doesn't) matter\b"
)
_NUMBER_WORDS = {"half an": 0.5, "an": 1, "one": 1, "two": 2}


def read_time_limit(message: str) -> Optional[int]:
    """Longest delivery time in minutes stated in a chat message. 0 means "no limit"; None means not mentioned."""
    text = message.lower().replace("’", "'")
    found = []
    # "under 300, 30 minutes": next to a budget, a plain time is a limit too.
    patterns = _TIME_LIMIT + ([_PLAIN_TIME] if read_budget(message) else [])
    for pattern in patterns:
        for match in pattern.finditer(text):
            number = _NUMBER_WORDS.get(match["number"]) or float(match["number"])
            minutes = round(number * (60 if match["unit"].startswith("h") else 1))
            if minutes > 0:
                found.append((match.end("unit"), minutes))
    if found:
        return max(found)[1]  # the last one stated wins
    return 0 if _NO_TIME_LIMIT.search(text) or _NO_LIMITS.search(text) else None
