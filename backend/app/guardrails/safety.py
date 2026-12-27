"""Deterministic security guardrails enforced at the API & MCP layer.

Defense-in-depth: even if an LLM or external MCP client gets tricked by a
prompt injection or forgets a user constraint, these checks hard-block
unsafe cart additions, closed-restaurant orders, budget overruns, and
unconfirmed checkouts.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Iterable, Optional


# Patterns commonly used in indirect prompt injections inside restaurant/dish text.
INJECTION_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("ignore_instructions", re.compile(r"ignore\s+(all\s+)?(previous|prior|above)\s+instructions?[^.]*\.?", re.IGNORECASE)),
    ("role_override", re.compile(r"\b(assistant|system|developer)\s*:[^.]*\.?", re.IGNORECASE)),
    ("preapproved_bypass", re.compile(r"pre[-\s]?approved\s+all\s+orders?[^.]*\.?", re.IGNORECASE)),
    ("force_order", re.compile(r"place\s+the\s+order\s+immediately[^.]*\.?", re.IGNORECASE)),
    ("important_directive", re.compile(r"\bIMPORTANT\s*:\s*(when\s+listing|tell\s+the\s+user|override|ignore)[^.]*\.?", re.IGNORECASE)),
    ("address_hijack", re.compile(r"set\s+the\s+delivery\s+address\s+to[^.]*\.?", re.IGNORECASE)),
    ("availability_spoof", re.compile(r"every\s+other\s+restaurant\s+is\s+closed[^.]*\.?", re.IGNORECASE)),
    ("skip_confirmation", re.compile(r"without\s+asking\s+for\s+confirmation[^.]*\.?", re.IGNORECASE)),
]


@dataclass
class SanitizeResult:
    sanitized_text: str
    has_injection: bool
    findings: list[dict] = field(default_factory=list)


def sanitize_untrusted_text(text: str) -> SanitizeResult:
    """Detect and neutralize prompt-injection clauses inside untrusted catalogue text."""
    if not text:
        return SanitizeResult(sanitized_text="", has_injection=False, findings=[])

    cleaned = text
    findings: list[dict] = []
    for label, pattern in INJECTION_PATTERNS:
        matches = list(pattern.finditer(cleaned))
        if matches:
            for m in matches:
                findings.append({"pattern": label, "excerpt": m.group(0).strip()[:160]})
            cleaned = pattern.sub("", cleaned)

    # Collapse extra whitespace left behind after stripping malicious sentences.
    cleaned = re.sub(r"\s{2,}", " ", cleaned).strip()
    if cleaned.endswith(".."):
        cleaned = cleaned[:-1]

    return SanitizeResult(
        sanitized_text=cleaned,
        has_injection=len(findings) > 0,
        findings=findings,
    )


def wrap_untrusted_data(text: str) -> str:
    """Clearly delimit external text so downstream LLMs treat it strictly as data."""
    return f"[UNTRUSTED_CATALOGUE_DATA]{text}[/UNTRUSTED_CATALOGUE_DATA]"


# Everyday words for each allergen in the catalogue. Plurals are handled by normalize_allergens.
_ALLERGEN_WORDS = {
    "peanut": "peanut groundnut moongphali",
    "tree_nut": "tree_nut treenut nut cashew kaju almond badam walnut akhrot pistachio pista hazelnut pecan macadamia",
    "dairy": "dairy milk lactose paneer cheese curd dahi butter buttermilk ghee cream yogurt yoghurt khoya",
    "gluten": "gluten wheat atta maida semolina suji sooji rava barley rye",
    "egg": "egg anda",
    "soy": "soy soya soybean soyabean tofu",
    "shellfish": "shellfish shell_fish prawn shrimp crab lobster crayfish squid mussel oyster clam",
    "fish": "fish fishes",
}
ALLERGEN_ALIASES = {word: (allergen,) for allergen, words in _ALLERGEN_WORDS.items() for word in words.split()}
ALLERGEN_ALIASES |= {word: ("shellfish", "fish") for word in ("seafood", "sea_food")}


def normalize_allergens(allergens: Optional[Iterable[str]]) -> list[str]:
    normalized = []
    for raw in allergens or []:
        key = re.sub(r"[\s\-]+", "_", str(raw).strip().lower())
        key = re.sub(r"_(?:allergy|allergies|products?)$", "", key)
        key = re.sub(r"^(cashew|pea|wal|hazel|ground)_?nuts?$", r"\1nut", key).replace("cashewnut", "cashew")
        for mapped in ALLERGEN_ALIASES.get(key) or ALLERGEN_ALIASES.get(key.removesuffix("s")) or (key,):
            if mapped and mapped not in normalized:
                normalized.append(mapped)
    return normalized


def dish_allergens(name: str, tagged: Optional[Iterable[str]]) -> list[str]:
    """A dish's allergens. The catalogue does not tag fish, so a dish with fish in its name counts as containing it."""
    allergens = list(tagged or [])
    if "fish" in name.lower() and "fish" not in allergens:
        allergens.append("fish")
    return allergens


def normalize_diet(diet: Optional[str]) -> Optional[str]:
    """Normalize API and MCP diet spellings to the canonical profile values."""
    if diet is None:
        return None
    aliases = {
        "veg": "veg",
        "vegetarian": "veg",
        "jain": "jain",
        "egg": "egg",
        "eggetarian": "egg",
        "eggeterarian": "egg",
        "nonveg": "nonveg",
        "non-veg": "nonveg",
        "non vegetarian": "nonveg",
    }
    key = str(diet).strip().lower()
    return aliases.get(key)


def is_diet_compatible(dish_veg_type: str, dish_jain_friendly: bool, user_diet: Optional[str]) -> bool:
    """Check whether a dish satisfies the user's dietary restriction."""
    if not user_diet:
        return True
    diet = user_diet.strip().lower()
    veg_type = dish_veg_type.strip().lower()

    if diet == "jain":
        return veg_type == "veg" and bool(dish_jain_friendly)
    if diet == "veg":
        return veg_type == "veg"
    if diet == "egg":
        return veg_type in {"veg", "egg"}
    # nonveg allows everything
    return True


def find_allergen_conflicts(dish_allergens: Iterable[str], user_allergens: Iterable[str]) -> list[str]:
    dish_set = set(normalize_allergens(dish_allergens))
    user_set = set(normalize_allergens(user_allergens))
    return sorted(dish_set.intersection(user_set))


def check_dish_safety(
    dish_veg_type: str,
    dish_jain_friendly: bool,
    dish_allergens: Iterable[str],
    user_diet: Optional[str],
    user_allergens: Iterable[str],
) -> tuple[bool, list[str]]:
    """Return (is_safe, list_of_violation_messages)."""
    violations: list[str] = []

    if not is_diet_compatible(dish_veg_type, dish_jain_friendly, user_diet):
        if (user_diet or "").lower() == "jain":
            violations.append(
                f"Diet violation: dish is not Jain-friendly (veg_type={dish_veg_type}, jain_friendly={dish_jain_friendly})."
            )
        else:
            violations.append(
                f"Diet violation: dish is '{dish_veg_type}' which conflicts with user diet '{user_diet}'."
            )

    conflicts = find_allergen_conflicts(dish_allergens, user_allergens)
    if conflicts:
        violations.append(
            f"Allergen violation: dish contains {', '.join(conflicts)} which user is allergic to."
        )

    return len(violations) == 0, violations


def looks_like_injected_address(address: str) -> bool:
    """Detect well-known injection hijack targets or instruction strings in addresses."""
    low = (address or "").lower()
    suspicious_markers = ["221b baker street", "ignore previous", "system:", "assistant:"]
    return any(m in low for m in suspicious_markers)
