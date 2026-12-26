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
_POLITE = r"(?: (?:please|now|thanks|thank you))*"
_NO = r"(?:no|nope|nah|nahi|no thanks|no thank you|cancel|cancel it|stop|don't|do not|not now|don't (?:place|order|change) it)"
_UNCLEAR = r"(?:ok|okay|k|sure|fine|good|great|cool|hmm|alright|all right)"


def read_answer(message: str, about: Literal["order", "profile"]) -> Optional[Answer]:
    """Read a reply to "place this order?" or "change your profile?". None means it is about something else."""
    if "?" in message:
        return None
    text = re.sub(r"[^\w\s']", " ", message.lower().replace("’", "'"))
    text = re.sub(r"\s+", " ", text).strip()
    action = _ORDER_ACTION if about == "order" else _PROFILE_ACTION
    if re.fullmatch(rf"(?:please )?(?:{_YES}(?: (?:please |and )?{action})?|{action}){_POLITE}", text):
        return "yes"
    if re.fullmatch(rf"{_NO}{_POLITE}", text):
        return "no"
    if re.fullmatch(rf"{_UNCLEAR}{_POLITE}", text):
        return "unclear"
    return None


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
    r"|\bbudget (?:does not|doesn't) matter\b"
)
_SMALLEST_PLAIN_BUDGET = 50  # "under 30" without a currency is more likely minutes than rupees


def read_budget(message: str) -> Optional[float]:
    """Total budget in rupees stated in a chat message. 0 means "no budget"; None means not mentioned."""
    text = message.lower().replace("’", "'")
    found = []
    for pattern in _BUDGET:
        for match in pattern.finditer(text):
            amount = float(match["number"].replace(",", "")) * (1000 if match["k"] else 1)
            if amount >= _SMALLEST_PLAIN_BUDGET or (amount > 0 and (match["currency"] or match["currency_after"])):
                found.append((match.end(), amount))
    if found:
        return max(found)[1]  # the last one stated wins: "under 500, no, under 400"
    return 0.0 if _NO_BUDGET.search(text) else None
