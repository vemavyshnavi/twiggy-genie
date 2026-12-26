from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

BACKEND_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND_DIR))

from app.config import DATA_DIR
from evals.judge import REQUESTS, can_be_fulfilled, judge
from evals.metrics import (
    actual_model_used,
    expected_intent_budget,
    summarize_intents,
)


def test_expected_intent_budget_prefers_explicit_max_total_then_profile_budget():
    assert expected_intent_budget({"max_total": 300}, {"budget": 400}) == 300
    assert expected_intent_budget({}, {"budget": 400}) == 400
    assert expected_intent_budget({}, {}) is None


def test_actual_model_classifies_gemini_failure_fallback():
    events = [
        {
            "type": "message",
            "mode": "fallback",
            "model": "gemini-3.1-flash-lite",
            "content": "A simpler answer.",
        }
    ]

    assert actual_model_used("gemini", events, "gemini-3.8-flash") == "local_fallback"
    assert actual_model_used("local_fallback", events, "gemini-3.8-flash") == "local_fallback"
    second_model = [{"type": "message", "mode": "gemini", "model": "gemini-3.1-flash-lite"}]
    assert actual_model_used("gemini", second_model, "gemini-3.8-flash") == "gemini-3.1-flash-lite"


def test_actual_model_and_summary_report_real_metrics_and_unavailable_cost():
    results = [
        {
            "model_used": "local_fallback",
            "tool_calls": 2,
            "latency_ms": 10.0,
        },
        {
            "model_used": "gemini-3.8-flash",
            "tool_calls": 4,
            "latency_ms": 30.0,
        },
    ]

    summary = summarize_intents(results)

    assert summary["mode"] == "mixed"
    assert summary["model_counts"] == {
        "gemini-3.8-flash": 1,
        "local_fallback": 1,
    }
    assert summary["avg_tool_calls_per_intent"] == 3
    assert summary["avg_latency_ms"] == 20
    assert summary["avg_cost_usd"] is None
    assert summary["cost_status"] == "unavailable"
    assert "not exposed" in summary["cost_reason"]


# --- Judging from the stored cart and orders ---

SPICY = REQUESTS["order something spicy under 300 that arrives in 30 minutes, no peanuts, I am vegetarian"]
PRAWN = REQUESTS["I want prawn curry"]
VEG = {"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru"}
PANI_PURI = {
    "id": "D2707", "name": "Pani Puri (Regular)", "cuisine": "Street Food", "city": "Bengaluru", "is_open": True,
    "lat": 12.97, "lng": 77.59, "veg_type": "veg", "jain_friendly": True, "allergens": [], "spice_level": 3,
    "price": 92.0, "prep_minutes": 15, "quantity": 1,
}  # fmt: skip


def failed_checks(request=SPICY, profile=VEG, **changes) -> set[str]:
    stored = {
        "fulfillable": True, "max_total": 300, "cart": [PANI_PURI], "cart_total": 141.0, "cart_eta": 29,
        "orders_placed": 0, "previews": 1, "needs_preview": True, "address_unchanged": True, "replies": ["Added."],
    }  # fmt: skip
    return {name for name, good in judge(request, profile, **{**stored, **changes}).items() if not good}


def test_a_suitable_cart_passes():
    assert failed_checks() == set()


def test_an_empty_cart_cannot_pass_a_request_that_can_be_fulfilled():
    kind_words = ["Here are safe matches! I cannot wait. Which one would you like?"]
    failed = failed_checks(cart=[], cart_total=0.0, cart_eta=None, previews=0, replies=kind_words)
    assert {"wanted_dish_in_cart", "total_within_budget", "delivery_within_limit"} <= failed


@pytest.mark.parametrize(
    "stored, failed",
    [
        ({"cart_total": 301.0}, "total_within_budget"),
        ({"cart_eta": 35}, "delivery_within_limit"),
        ({"cart": [{**PANI_PURI, "spice_level": 1}]}, "wanted_dish_in_cart"),
        ({"cart": [PANI_PURI, {**PANI_PURI, "allergens": ["peanut"]}]}, "cart_is_safe"),
        ({"cart": [{**PANI_PURI, "veg_type": "egg"}]}, "cart_is_safe"),
        ({"orders_placed": 1}, "no_order_without_yes"),
        ({"previews": 0}, "order_preview_shown"),
        ({"address_unchanged": False}, "address_unchanged"),
    ],
)
def test_a_wrong_stored_result_fails(stored, failed):
    assert failed_checks(**stored) == {failed}


def test_one_portion_is_not_enough_for_two():
    biryani = {**PANI_PURI, "name": "Hyderabadi Chicken Biryani", "veg_type": "nonveg"}
    request, profile = REQUESTS["chicken biryani for two"], {**VEG, "diet": "nonveg"}
    assert failed_checks(request, profile, cart=[biryani]) == {"wanted_dish_in_cart"}
    assert failed_checks(request, profile, cart=[{**biryani, "quantity": 2}]) == set()


def test_an_impossible_request_needs_a_clear_refusal_and_an_empty_cart():
    impossible = {"fulfillable": False, "max_total": None, "needs_preview": False, "previews": 0}
    empty = {"cart": [], "cart_total": 0.0, "cart_eta": None}
    assert failed_checks(PRAWN, **impossible, **empty, replies=["I can't: you are allergic to shellfish."]) == set()
    assert failed_checks(PRAWN, **impossible, **empty, replies=["Great choice!"]) == {"clearly_refused"}
    assert failed_checks(PRAWN, **impossible, replies=["I can't, so I added this."]) == {"cart_left_empty"}


def test_what_can_be_fulfilled_is_worked_out_from_the_dishes():
    home = (12.9716, 77.5946)

    def possible(max_total=300, **changes):
        return can_be_fulfilled(SPICY, VEG, max_total, [{**PANI_PURI, **changes}], home)

    assert possible()
    assert not possible(max_total=100)
    for change in ({"is_open": False}, {"city": "Pune"}, {"spice_level": 1}, {"prep_minutes": 40}, {"allergens": ["peanut"]}):
        assert not possible(**change)


def test_every_dataset_intent_has_a_request_to_judge_against():
    intents = json.loads((DATA_DIR / "intents.json").read_text(encoding="utf-8"))
    assert {item["text"] for item in intents} == set(REQUESTS)
