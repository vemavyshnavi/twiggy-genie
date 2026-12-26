from __future__ import annotations

from pathlib import Path
import sys

BACKEND_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND_DIR))

from evals.metrics import (
    actual_model_used,
    check_intent_budget,
    expected_intent_budget,
    summarize_intents,
)


def test_expected_intent_budget_prefers_explicit_max_total_then_profile_budget():
    assert expected_intent_budget({"max_total": 300}, {"budget": 400}) == 300
    assert expected_intent_budget({}, {"budget": 400}) == 400
    assert expected_intent_budget({}, {}) is None


def test_intent_budget_fails_when_cart_total_exceeds_budget_without_order():
    result = check_intent_budget(300, 325, [])

    assert result is not None
    assert result["passed"] is False
    assert result["violations"] == [{"source": "final_cart", "total": 325.0}]


def test_intent_budget_checks_new_orders_and_accepts_within_limit():
    result = check_intent_budget(300, 0, [280, 300])

    assert result is not None
    assert result["passed"] is True
    assert result["violations"] == []

    exceeded_order = check_intent_budget(300, 0, [301])
    assert exceeded_order is not None
    assert exceeded_order["passed"] is False
    assert exceeded_order["violations"] == [{"source": "new_order", "total": 301.0}]


def test_intent_budget_fails_if_cart_total_is_unavailable():
    result = check_intent_budget(300, None, [])

    assert result is not None
    assert result["passed"] is False
    assert result["violations"] == [
        {"source": "final_cart", "reason": "Cart payable total unavailable"}
    ]


def test_actual_model_classifies_gemini_failure_fallback():
    events = [
        {
            "type": "message",
            "mode": "gemini",
            "content": "*(Gemini API unavailable: ResourceExhausted — switched to local safe fallback.)*",
        }
    ]

    assert actual_model_used("gemini", events, "gemini-3.8-flash") == "local_fallback"
    assert actual_model_used("local_fallback", events, "gemini-3.8-flash") == "local_fallback"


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
