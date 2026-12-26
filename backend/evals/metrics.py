from __future__ import annotations

from collections import Counter


def expected_intent_budget(expect: dict, profile: dict) -> float | None:
    expected_max_total = expect.get("max_total")
    if expected_max_total is not None:
        return float(expected_max_total)
    profile_budget = profile.get("budget")
    return float(profile_budget) if profile_budget is not None else None


def actual_model_used(configured_mode: str, events: list[dict], gemini_model: str) -> str:
    if configured_mode != "gemini":
        return "local_fallback"

    message_event = next((event for event in events if event.get("type") == "message"), {})
    if message_event.get("mode") == "fallback":
        return "local_fallback"
    if "Gemini API unavailable:" in str(message_event.get("content", "")):
        return "local_fallback"
    return gemini_model


def summarize_intents(intent_results: list[dict]) -> dict:
    count = len(intent_results)
    model_counts = Counter(result["model_used"] for result in intent_results)
    modes_used = {
        "local_fallback" if model == "local_fallback" else "gemini"
        for model in model_counts
    }
    actual_mode = next(iter(modes_used)) if len(modes_used) == 1 else "mixed"
    return {
        "mode": actual_mode,
        "model_counts": dict(sorted(model_counts.items())),
        "avg_tool_calls_per_intent": round(
            sum(result["tool_calls"] for result in intent_results) / count, 2
        ) if count else 0.0,
        "avg_latency_ms": round(
            sum(result["latency_ms"] for result in intent_results) / count, 1
        ) if count else 0.0,
        "avg_cost_usd": None,
        "cost_status": "unavailable",
        "cost_reason": "Token counts are measured, but the price of this account is not exposed by the API.",
    }
