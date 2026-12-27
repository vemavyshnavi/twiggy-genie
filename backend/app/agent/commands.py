"""Cart and order messages the simpler reply understands when Gemini is unavailable.

Every change goes through the same tools as the assistant's, so the same safety checks apply.
Anything not clearly understood changes nothing and gets a question.
"""

from __future__ import annotations

import re
from typing import Any, Optional

from sqlalchemy.orm import Session

from app.db.models import ChatMessage, User
from app.guardrails.safety import ALLERGEN_ALIASES, normalize_allergens
from app.mcp_server import execute_mcp_tool_for_user

_NUMBERS = {w: n for n, w in enumerate("one two three four five six seven eight nine ten".split(), 1)}
_ORDINALS = {"first": 0, "1st": 0, "second": 1, "2nd": 1, "third": 2, "3rd": 2, "fourth": 3, "4th": 3, "fifth": 4, "5th": 4, "last": -1}
_QTY = rf"(?:\d{{1,2}}|{'|'.join(_NUMBERS)})"
_NTH = rf"(?:the )?(?P<nth>{'|'.join(_ORDINALS)})(?: (?:one|dish|option|item))?"
_ADD = re.compile(
    rf"add (?:(?P<qty>{_QTY}) (?:of )?)?(?:{_NTH}|(?P<id>d\d{{4}})|(?P<it>it|that|this|that one|this one))(?: to (?:my |the )?cart)?"
)
_QUANTITY = re.compile(rf"(?:make (?:it|that)|i want) (?P<qty>{_QTY})(?: of (?:them|those|it|that))?")
_REMOVE = re.compile(r"(?:remove|delete|take out|take off) (?P<what>.+?)(?: from (?:my |the )?cart)?")
_SWAP_TO = re.compile(rf"(?:swap|change|replace|switch)(?: it| that)? (?:for|to|with) {_NTH}")
_MILDER = re.compile(r"less spicy|less spice|milder|not (?:so|as|too) spicy")
_TRACK = re.compile(r"\bwhere(?: is|'s)? (?:my |the )?(?:order|food)\b|\btrack (?:my |the )?order\b|\border status\b|\bmera order kahan\b")
_CHECKOUT = re.compile(r"\bcheck ?out\b|\bplace (?:the |my )?order\b")


def shown_dish_ids(db: Session, user_id: int, session_id: str) -> list[str]:
    """Dish IDs of the latest reply that listed any, in the order the user saw them."""
    replies = (
        db.query(ChatMessage.content)
        .filter(ChatMessage.user_id == user_id, ChatMessage.session_id == session_id, ChatMessage.role == "assistant")
        .order_by(ChatMessage.id.desc())
        .limit(8)
    )
    for (content,) in replies:
        ids = list(dict.fromkeys(re.findall(r"\bD\d{4}\b", content)))
        if ids:
            return ids
    return []


def _number(text: str) -> int:
    return _NUMBERS.get(text) or int(text)


def _plain(message: str) -> str:
    """The message without punctuation and politeness, so that whole commands can be matched."""
    text = re.sub(r"[^\w\s']", " ", message.lower().replace("\u2019", "'"))
    text = re.sub(r"\b(?:please|pls|plz|thanks|thank you|now|instead|can you|could you)\b", " ", text)
    return " ".join(text.split())


def read_command(user: User, message: str, turn: Any) -> Optional[str]:
    """The reply to a cart or order message, or None if the message is something else."""
    text = _plain(message)
    low = message.lower()

    if _TRACK.search(low):
        return _track(turn)
    negated = re.search(r"\b(?:don't|dont|do not|never|mat)\b", low)
    if negated and re.search(r"\b(?:add|remove|delete|swap|make it|check ?out|place)\b", low):
        return "I have not changed anything. What would you like me to do with your cart?"
    if _CHECKOUT.search(low):
        result = turn.call("prepare_order", {})
        return "" if result["ok"] else f"I can't check out yet. {result['error']}"
    if "allergic" in low and not re.search(r"\bnot allergic\b", low) and "?" not in message:
        return _new_allergy(user, low, turn)
    if match := _SWAP_TO.fullmatch(text):
        return _swap_to(turn, match["nth"])
    if _MILDER.search(low) and re.search(r"\b(?:swap|change|replace|switch|instead|make it)\b", low):
        return _milder(turn)
    if match := _ADD.fullmatch(text):
        return _add(turn, match)
    if match := _QUANTITY.fullmatch(text):
        return _set_quantity(turn, _number(match["qty"]))
    if match := _REMOVE.fullmatch(text):
        if not re.search(r"\b(?:budget|limits?|time|allerg\w*)\b", text):
            return _remove(turn, match["what"])
    if re.match(r"(?:add|remove|delete|swap|make (?:it|that) (?:\d|one|two|three))\b", text) and not re.search(r"\d+ (?:min|hour)", text):
        return (
            "I am not sure which dish you mean, so I have not changed anything. "
            "Say for example **add the first one**, **add D0001**, **make it two** or **remove it**."
        )
    return None


def _cart(turn: Any) -> dict:
    return turn.call("get_cart", {}).get("cart") or {"items": []}


def _which(items: list[dict], action: str) -> str:
    names = ", ".join(f"**{i['name']}**" for i in items)
    return f"Your cart has {names}. Which one should I {action}? I have not changed anything."


def _changed(result: dict) -> str:
    if not result["ok"]:
        return f"I did not change your cart. {result['error']}"
    cart = result["cart"]
    if not cart["items"]:
        return "Your cart is now empty."
    items = ", ".join(f"{i['quantity']}\u00d7 {i['name']}" for i in cart["items"])
    return (
        f"Your cart now has {items} from {cart['restaurant']['name']}. "
        f"Total payable: **\u20b9{cart['total']:.2f}**, about {cart['eta_minutes']} minutes."
    )


def _add(turn: Any, match: re.Match) -> str:
    quantity = _number(match["qty"]) if match["qty"] else 1
    if match["id"]:
        dish_id = match["id"].upper()
    elif not turn.shown:
        return "I have not shown you a list yet. Which dish or cuisine should I search for?"
    elif match["nth"]:
        index = _ORDINALS[match["nth"]]
        if index >= len(turn.shown):
            return f"My last list had only {len(turn.shown)}. Which one should I add?"
        dish_id = turn.shown[index]
    elif len(turn.shown) == 1:
        dish_id = turn.shown[0]
    else:
        return f"I showed you {len(turn.shown)} dishes. Which one should I add: the first, the second or another?"
    result = turn.call("add_to_cart", {"dish_id": dish_id, "quantity": quantity})
    if turn.conflict:
        return ""  # the server asks whether to replace the cart
    return _changed(result)


def _set_quantity(turn: Any, quantity: int) -> str:
    items = _cart(turn)["items"]
    if not items:
        return f"Your cart is currently empty. Which dish would you like {quantity} of?"
    if len(items) > 1:
        return _which(items, f"make {quantity}")
    item = items[0]
    extra = quantity - item["quantity"]
    if extra > 0:  # adding runs the safety, opening, city and delivery time checks again
        return _changed(turn.call("add_to_cart", {"dish_id": item["dish_id"], "quantity": extra}))
    if quantity < 1:
        return "To take it out, say **remove it**. I have not changed anything."
    return _changed(turn.call("update_cart_item", {"dish_id": item["dish_id"], "quantity": quantity}))


def _remove(turn: Any, what: str) -> str:
    items = _cart(turn)["items"]
    if not items:
        return "Your cart is already empty."
    if what in ("it", "that", "this", "that one", "this one"):
        matches = items
    else:
        name = what.removeprefix("the ").strip()
        matches = [i for i in items if re.search(rf"\b{re.escape(name)}\b", i["name"].lower())]
    if len(matches) != 1:
        return _which(items, "remove")
    return _changed(turn.call("remove_from_cart", {"dish_id": matches[0]["dish_id"]}))


def _milder(turn: Any) -> str:
    cart = _cart(turn)
    items = cart["items"]
    if not items:
        return "Your cart is empty, so there is nothing to swap. What would you like to eat?"
    if len(items) > 1:
        return _which(items, "swap")
    menu = turn.call("get_menu", {"restaurant_id": cart["restaurant"]["id"], "safe_for_user_only": True})
    if not menu["ok"]:
        return f"I did not change your cart. {menu['error']}"
    # Read directly: the current dish may be over a limit stated later, and limits would hide it.
    current = execute_mcp_tool_for_user("get_menu", {"restaurant_id": cart["restaurant"]["id"]}, turn.user_id)
    spice = next((d["spice_level"] for d in current.get("dishes", []) if d["id"] == items[0]["dish_id"]), None)
    options = [d for d in menu["dishes"] if spice is not None and d["spice_level"] < spice]
    if not options:
        return (
            f"I found nothing less spicy than **{items[0]['name']}** that is safe for you at {cart['restaurant']['name']}. "
            "Your cart is unchanged."
        )

    def kind(name: str) -> str:
        return re.sub(r"\s*\(.*?\)", "", name).split()[-1].lower()

    same = [d for d in options if kind(d["name"]) == kind(items[0]["name"])]
    if len(same) == 1:
        return _replace(turn, items[0], same[0]["id"])
    listed = (same or options)[:5]
    lines = "\n".join(
        f"{n}. **{d['name']}** (`{d['id']}`): \u20b9{d['price']:.0f}, spice {d['spice_level']}/5" for n, d in enumerate(listed, 1)
    )
    return (
        f"These are less spicy than **{items[0]['name']}** (spice {spice}/5):\n{lines}\n\n"
        "Say for example **swap it for the first one**. Your cart is unchanged."
    )


def _swap_to(turn: Any, nth: str) -> str:
    items = _cart(turn)["items"]
    if len(items) > 1:
        return _which(items, "swap")
    index = _ORDINALS[nth]
    if not items or index >= len(turn.shown):
        return "I am not sure what to swap, so I have not changed anything. Which dish would you like?"
    return _replace(turn, items[0], turn.shown[index])


def _replace(turn: Any, old: dict, new_id: str) -> str:
    """Add the new dish first, so the old one stays if the new one is refused."""
    if new_id == old["dish_id"]:
        return "That dish is already in your cart."
    result = turn.call("add_to_cart", {"dish_id": new_id, "quantity": old["quantity"]})
    if turn.conflict:
        return ""
    if result["ok"]:
        result = turn.call("update_cart_item", {"dish_id": old["dish_id"], "quantity": 0})
    return _changed(result)


def _track(turn: Any) -> str:
    result = turn.call("list_orders", {})
    if not result["ok"]:
        return "I could not read your orders. Please check the Orders page."
    orders = result["orders"]
    if not orders:
        return "You have no orders yet."
    active = [o for o in orders if o["status"] not in ("DELIVERED", "CANCELLED")]
    return "\n".join(
        f"Order **{o['id']}** from **{o['restaurant_name']}** (\u20b9{o['total']:.2f}) is "
        f"**{o['status'].replace('_', ' ').lower()}**."
        for o in (active or orders[:1])
    )


def _new_allergy(user: User, low: str, turn: Any) -> str:
    """Propose adding allergens the user names. It is saved only after their yes."""
    words = re.findall(r"[a-z_]+", low.replace("sea food", "seafood"))
    named = [w for w in words if w in ALLERGEN_ALIASES or w.removesuffix("s") in ALLERGEN_ALIASES]
    if not named:
        return "Which allergen is it? I know peanut, tree nut, dairy, gluten, egg, soy, shellfish and fish."
    current = normalize_allergens(user.allergens)
    wanted = normalize_allergens(current + named)
    if wanted == current:
        return f"Your profile already excludes {', '.join(normalize_allergens(named))}."
    turn.call("update_user_preferences", {"allergens": wanted})
    return ""  # the server asks the user to confirm
