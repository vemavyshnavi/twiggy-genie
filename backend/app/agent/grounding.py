"""Keep dish names, IDs, prices and delivery times in Genie's replies equal to what the tools returned.

The model is asked to write [[D0001]] for a dish, and the server fills in the real details. Anything the
model types itself is checked line by line. If a line does not match a tool result, the server writes the reply.
"""

from __future__ import annotations

import re
from typing import Any, Iterable, Optional

_MARKER = re.compile(r"\[\[\s*(D\d{4})\s*\]\]", re.I)
_DISH_ID = re.compile(r"\b(D\d{4})\b", re.I)
_RESTAURANT_ID = re.compile(r"\b(R\d{3})\b", re.I)
_NUMBER = r"\d[\d,]*(?:\.\d+)?"
_AMOUNT = re.compile(rf"(?:₹|\brs\.?|\binr)\s*({_NUMBER})|({_NUMBER})\s*(?:₹|/-|rs\b|rupees\b|inr\b)", re.I)
_MINUTES = re.compile(r"(?:(\d{1,3})\s*(?:-|–|to)\s*)?(\d{1,3})\s*-?\s*(?:m|mins?|minutes?)\b", re.I)
_BULLET = re.compile(r"^\s*(?:[-*•]|\d+[.)])\s+")
_VARIANT = r"(?:\s*\((?:Coastal|Combo|Large|Regular|Special)\)){0,2}"
_MONEY_LABEL = re.compile(r"\b(?:price|total|subtotal|gst|tax|taxes|delivery|fees?|budget|cost|costs|limit|payable)\b", re.I)

_AMOUNT_KEYS = (
    "price", "unit_price", "line_total", "estimated_total_with_fees", "estimated_gst", "estimated_delivery_fee",
    "subtotal", "gst", "delivery_fee", "total", "max_budget", "high_value_threshold", "applicable_budget",
)  # fmt: skip
_MINUTE_KEYS = ("eta_minutes", "max_eta_minutes")


def _amounts(text: str) -> set[float]:
    return {float((a or b).replace(",", "")) for a, b in _AMOUNT.findall(text)}


def _minutes(text: str) -> set[float]:
    return {float(n) for pair in _MINUTES.findall(text) for n in pair if n}


def _known(value: float, facts: Iterable[float]) -> bool:
    """Exact, or rounded to a whole rupee."""
    return any(abs(value - fact) < 0.005 or (value == int(value) and abs(value - fact) < 1) for fact in facts)


def base_name(name: str) -> str:
    return re.sub(r"\s*\(.*\)", "", name).strip().lower()


class Facts:
    """Everything the tools have returned in this chat."""

    def __init__(self) -> None:
        self.dishes: dict[str, dict] = {}
        self.restaurants: dict[str, str] = {}
        self.amounts: set[float] = set()
        self.minutes: set[float] = set()
        self.errors = ""

    def add(self, result: Any) -> list[str]:
        """Learn from a tool result. Returns the IDs of the dishes in it."""
        seen: list[str] = []
        if isinstance(result, dict) and not result.get("ok", True):
            error = str(result.get("error", ""))
            self.errors += f"\n{error}"
            self.amounts |= _amounts(error)
            self.minutes |= _minutes(error)
        self._walk(result, seen, set(), set(), None)
        return list(dict.fromkeys(seen))

    def _walk(self, node: Any, seen: list, amounts: set, minutes: set, restaurant: Optional[str]) -> None:
        if isinstance(node, list):
            for child in node:
                self._walk(child, seen, amounts, minutes, restaurant)
            return
        if not isinstance(node, dict):
            return
        own_amounts = {float(node[k]) for k in _AMOUNT_KEYS if isinstance(node.get(k), (int, float))}
        own_minutes = {float(node[k]) for k in _MINUTE_KEYS if isinstance(node.get(k), (int, float))}
        self.amounts |= own_amounts
        self.minutes |= own_minutes

        if "restaurant_id" in node and node.get("restaurant_name"):
            self.restaurants[node["restaurant_id"]] = node["restaurant_name"]
        if "cuisine" in node and "id" in node:
            self.restaurants[node["id"]] = node["name"]

        dish_id = node.get("dish_id") or (node.get("id") if "veg_type" in node else None)
        if dish_id and node.get("name"):
            dish = self.dishes.setdefault(dish_id, {"id": dish_id, "amounts": set(), "minutes": set()})
            dish["name"] = node["name"]
            dish["restaurant"] = node.get("restaurant_name") or restaurant or dish.get("restaurant")
            for key, source in (
                ("price", "price"), ("price", "unit_price"), ("total", "estimated_total_with_fees"),
                ("eta", "eta_minutes"), ("spice", "spice_level"),
            ):  # fmt: skip
                if node.get(source) is not None:
                    dish[key] = node[source]
            dish["amounts"] |= own_amounts | amounts
            dish["minutes"] |= own_minutes | minutes
            seen.append(dish_id)
            return

        # A cart or an order: its totals and delivery time may be mentioned next to its dishes.
        holds_items = "items" in node
        place = node.get("restaurant")
        name = node.get("restaurant_name") or (place.get("name") if isinstance(place, dict) else None) or restaurant
        for key, child in node.items():
            if key != "details":
                self._walk(
                    child, seen, own_amounts if holds_items else amounts, own_minutes if holds_items else minutes, name
                )

    def remember(self, ids: Iterable[str]) -> list[dict]:
        """A JSON form of these dishes, so later messages in the chat can still refer to them."""
        return [
            {**self.dishes[i], "amounts": sorted(self.dishes[i]["amounts"]), "minutes": sorted(self.dishes[i]["minutes"])}
            for i in ids
        ]

    def recall(self, saved: Iterable[dict]) -> None:
        for dish in saved:
            self.dishes[dish["id"]] = {**dish, "amounts": set(dish["amounts"]), "minutes": set(dish["minutes"])}
            self.amounts |= set(dish["amounts"])
            self.minutes |= set(dish["minutes"])


def dish_line(dish: dict) -> str:
    text = f"**{dish['name']}** (`{dish['id']}`)"
    if dish.get("restaurant"):
        text += f" at {dish['restaurant']}"
    if dish.get("price") is not None:
        text += f": ₹{dish['price']:.0f}"
    if dish.get("total") is not None:
        text += f", about ₹{dish['total']:.0f} with GST and delivery"
    if dish.get("spice") is not None:
        text += f", spice {dish['spice']}/5"
    if dish.get("eta") is not None:
        text += f", {dish['eta']} min"
    return text


def dish_list(dishes: list[dict]) -> str:
    return "\n".join(f"{n}. {dish_line(dish)}" for n, dish in enumerate(dishes, 1))


class Checker:
    def __init__(self, facts: Facts, catalogue_names: Iterable[str], user_text: str, limits: Iterable[float]):
        self.facts = facts
        names = sorted({base_name(n) for n in catalogue_names}, key=len, reverse=True)
        self.name = re.compile(rf"\b((?:{'|'.join(map(re.escape, names))}){_VARIANT})", re.I)
        self.user_text = user_text.lower()
        self.said = f"{self.user_text}\n{facts.errors}".lower()
        # Numbers the user stated, or a limit in force, may appear anywhere.
        self.allowed = {float(n.replace(",", "")) for n in re.findall(_NUMBER, user_text)} | set(limits)

    def _named(self, mention: str) -> list[dict]:
        """The known dishes a written name can mean. "Pav Bhaji (Special)" must match the size too."""
        wanted = re.sub(r"\s+", " ", mention).strip().lower()
        exact = "(" in wanted
        return [d for d in self.facts.dishes.values() if (d["name"].lower() if exact else base_name(d["name"])) == wanted]

    def check(self, text: str) -> tuple[Optional[str], list[str]]:
        """Return (final reply or None if something does not match, IDs of the dishes it is about)."""
        out: list[str] = []
        about: list[str] = []
        ok = True
        current: list[dict] = []  # the dish that the following detail lines describe
        for line in text.split("\n"):
            if not line.strip():
                current = []
                out.append(line)
                continue
            fixed, dishes, good = self._line(line, current)
            ok = ok and good
            about.extend(d["id"] for d in dishes)
            current = dishes or current
            out.append(fixed)
        return ("\n".join(out) if ok else None), list(dict.fromkeys(about))

    def _line(self, line: str, current: list[dict]) -> tuple[str, list[dict], bool]:
        rest = _MARKER.sub(" ", line)
        cited = [i.upper() for i in _MARKER.findall(line) + _DISH_ID.findall(rest)]
        mentions = [m.strip() for m in self.name.findall(rest)]
        amounts = {a for a in _amounts(rest) if not _known(a, self.allowed)}
        minutes = {m for m in _minutes(rest) if m not in self.allowed}
        bullet = _BULLET.match(line)

        if any(r.upper() not in self.facts.restaurants for r in _RESTAURANT_ID.findall(rest)):
            return line, [], False

        if cited:
            known = [self.facts.dishes[i] for i in dict.fromkeys(cited) if i in self.facts.dishes]
            # With a wrong ID, the dish the name belongs to is still worth showing.
            named = [d for m in mentions for d in self._named(m)[:1]]
            unknown = [i for i in cited if i not in self.facts.dishes]
            if unknown:
                # Fine only when it repeats an ID the user typed, for example "D0353 is not available".
                repeats = all(i.lower() in self.user_text for i in unknown) and not _MARKER.search(line)
                named_by_user = all(base_name(m) in self.said for m in mentions)
                if not (repeats and named_by_user) or amounts or minutes:
                    return line, known or named, False
                return line, [], True
            if any(not any(d in known for d in self._named(m)) for m in mentions):
                return line, known, False
            if amounts or minutes:
                if len(known) > 1 or not self._fits(known[0], amounts, minutes):
                    return line, known, False
            others = {n for n in self.facts.restaurants.values() if n not in {d.get("restaurant") for d in known}}
            if any(re.search(rf"{re.escape(n)}(?!\d)", rest) for n in others):
                return line, known, False
            if bullet and len(known) == 1 and (_MARKER.search(line) and (amounts or minutes) or not mentions):
                return bullet.group(0) + dish_line(known[0]), known, True
            return self._fill(line, bool(mentions)), known, True

        if mentions:
            matches = [self._named(m) for m in mentions]
            if amounts or minutes:
                fitting = [d for d in matches[0] if self._fits(d, amounts, minutes)]
                one_dish = len({base_name(m) for m in mentions}) == 1
                return line, fitting[:1] or matches[0][:1], bool(fitting) and one_dish
            good = all(found or base_name(m) in self.said for m, found in zip(mentions, matches))
            return line, [d for found in matches for d in found[:1]] if bullet else [], good

        if current and (bullet or line[:1].isspace()):
            return line, [], len(current) == 1 and self._fits(current[0], amounts, minutes) or not (amounts or minutes)
        if bullet and amounts and not _MONEY_LABEL.search(rest):
            return line, [], False  # a priced item that is not a dish any tool returned
        good = all(_known(a, self.facts.amounts) for a in amounts) and minutes <= self.facts.minutes
        return line, [], good

    @staticmethod
    def _fits(dish: dict, amounts: set[float], minutes: set[float]) -> bool:
        return all(_known(a, dish["amounts"]) for a in amounts) and minutes <= dish["minutes"]

    def _fill(self, line: str, named: bool) -> str:
        """Put the real names in place of markers, and of IDs the model wrote without a name."""
        whole_item = _BULLET.sub("", line).strip(" *.")
        if _MARKER.fullmatch(whole_item):
            return _MARKER.sub(lambda m: dish_line(self.facts.dishes[m[1].upper()]), line).replace("****", "**")

        def short(match: re.Match) -> str:
            dish = self.facts.dishes[match[1].upper()]
            return f"{dish['name']} ({dish['id']})"

        if _MARKER.search(line) or named:
            return _MARKER.sub(short, line)
        return _DISH_ID.sub(short, line)
