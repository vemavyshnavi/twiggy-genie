"""Decisions the server makes in chat: placing orders, remembering the budget, changing the profile."""

import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from google.genai import types

from app.agent import genie
from app.agent.intent import read_answer, read_budget
from app.config import settings
from app.db.models import Dish, OrderConfirmation
from app.db.seed import seed_database
from app.db.session import SessionLocal, engine
from app.main import app
from app.mcp_server import MCP_TOOL_REGISTRY, execute_mcp_tool_for_user

ADD_DOSA = ("add_to_cart", {"dish_id": "D0001", "quantity": 1})  # ₹433.87 in total
CHECK_OUT = ("prepare_order", {})


@pytest.fixture(scope="module")
def client():
    with SessionLocal() as db:
        seed_database(db)
    yield TestClient(app)  # no lifespan: the MCP session manager can only start once per process
    engine.dispose()


@pytest.fixture
def gemini(monkeypatch):
    """A fake model that follows a script: tool calls as (name, args), a list of them, or text that ends the turn."""
    script: list = []

    async def generate_content(**_):
        step = script.pop(0)
        if isinstance(step, Exception):
            raise step
        calls = [step] if isinstance(step, tuple) else step if isinstance(step, list) else []
        parts = [types.Part(function_call=types.FunctionCall(name=n, args=a)) for n, a in calls]
        return types.GenerateContentResponse(
            candidates=[types.Candidate(content=types.Content(role="model", parts=parts or [types.Part(text=step)]))]
        )

    async def aclose():
        pass

    fake = SimpleNamespace(aio=SimpleNamespace(models=SimpleNamespace(generate_content=generate_content), aclose=aclose))
    monkeypatch.setattr(settings, "gemini_api_key", "test-key")
    monkeypatch.setattr(settings, "gemini_fallback_model", "")  # a failing step ends the script; other tests set it
    monkeypatch.setattr(genie.genai, "Client", lambda **_: fake)
    return script


class Chat:
    def __init__(self, client: TestClient, gemini: list, budget=None):
        body = {"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": budget}
        token = client.post("/api/eval/token", json=body).json()["token"]
        self.client, self.gemini, self.headers = client, gemini, {"Authorization": f"Bearer {token}"}

    def say(self, message: str, *model_steps) -> dict:
        self.gemini[:] = model_steps
        response = self.client.post("/api/v1/chat/stream", headers=self.headers, json={"message": message})
        events = [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")]
        assert self.gemini == [], "the model was not asked as expected"
        return {event["type"]: event for event in events}

    def get(self, path: str) -> dict:
        return self.client.get(f"/api/v1{path}", headers=self.headers).json()

    @property
    def orders(self) -> list:
        return self.get("/orders")["orders"]


@pytest.fixture
def chat(client, gemini):
    return Chat(client, gemini)


# --- 1. A clear yes after a shown preview places that exact order ---


def test_yes_places_the_previewed_order_without_asking_the_model(chat):
    shown = chat.say("Add a dosa and check out", ADD_DOSA, CHECK_OUT, "Anything else? Shall I add a drink?")
    preview = shown["order_preview"]["confirmation"]
    # The server writes the question, so "yes" cannot be an answer to something the model asked.
    assert "drink" not in shown["message"]["content"]
    assert "₹433.87" in shown["message"]["content"] and "Reply **yes**" in shown["message"]["content"]
    assert chat.orders == []

    placed = chat.say("Yes, place the order!")["order_placed"]["order"]

    assert [o["id"] for o in chat.orders] == [placed["id"]]
    assert placed["total"] == preview["summary"]["total"] == 433.87
    assert placed["delivery_address"] == preview["delivery_address"]
    assert [(i["dish_id"], i["quantity"]) for i in placed["items"]] == [("D0001", 1)]
    assert chat.get("/cart")["items"] == []


def test_the_model_cannot_place_an_order(chat):
    chat.say("Add a dosa and check out", ADD_DOSA, CHECK_OUT, "Done")
    result = chat.say("What is the ETA?", ("place_order", {"confirmation_id": "anything"}), "Your order is placed!")
    assert result["tool_result"]["summary"]["error_code"] == "TOOL_NOT_ALLOWED"
    assert chat.orders == []


def test_yes_only_counts_directly_after_the_preview(chat):
    chat.say("Add a dosa and check out", ADD_DOSA, CHECK_OUT, "Done")
    chat.say("Is it spicy?", "A little. Do you like spicy food?")
    chat.say("yes", "Great!")  # answers the model's question, so it goes to the model
    assert chat.orders == []


def test_no_and_unclear_replies_do_not_place_the_order(chat):
    chat.say("Add a dosa and check out", ADD_DOSA, CHECK_OUT, "Done")
    assert "reply **yes**" in chat.say("ok")["message"]["content"]
    assert "not placed" in chat.say("no")["message"]["content"]
    assert chat.orders == []
    assert chat.get("/cart")["item_count"] == 1


def test_yes_is_refused_when_the_cart_changed_after_the_preview(chat):
    chat.say("Add a dosa and check out", ADD_DOSA, CHECK_OUT, "Done")
    chat.client.patch("/api/v1/cart/items/D0001", headers=chat.headers, json={"quantity": 2})
    assert "I did not place the order" in chat.say("yes")["message"]["content"]
    assert chat.orders == []


def test_yes_is_refused_when_the_preview_expired(chat):
    token = chat.say("Add a dosa and check out", ADD_DOSA, CHECK_OUT, "Done")["order_preview"]["confirmation"]
    with SessionLocal() as db:
        conf = db.query(OrderConfirmation).filter_by(token=token["confirmation_token"]).one()
        conf.expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
        db.commit()
    assert "expired" in chat.say("yes")["message"]["content"]
    assert chat.orders == []


def test_preview_made_stale_in_the_same_turn_cannot_be_approved(chat):
    shown = chat.say("Check out", ADD_DOSA, CHECK_OUT, ("add_to_cart", {"dish_id": "D0001"}), "Added one more.")
    assert "order_preview" not in shown
    chat.say("yes", "Yes what?")
    assert chat.orders == []


def test_order_above_2000_needs_a_second_yes(chat):
    first = chat.say("8 dosas, check out", ("add_to_cart", {"dish_id": "D0001", "quantity": 8}), CHECK_OUT, "Done")
    total = first["order_preview"]["confirmation"]["summary"]["total"]
    assert total > 2000

    second = chat.say("yes")
    assert f"₹{total:.2f}" in second["message"]["content"] and "once more" in second["message"]["content"]
    assert chat.orders == []

    assert chat.say("yes")["order_placed"]["order"]["total"] == total
    assert len(chat.orders) == 1


def test_preview_survives_a_gemini_failure(chat):
    shown = chat.say("Add a dosa and check out", ADD_DOSA, CHECK_OUT, RuntimeError("gone"))
    assert shown["message"]["mode"] == "fallback"
    assert "Reply **yes**" in shown["message"]["content"]
    assert "order_placed" in chat.say("yes")


@pytest.mark.parametrize(
    "message, expected",
    [
        ("yes", "yes"), ("Yes please!", "yes"), ("haan ji", "yes"), ("place the order", "yes"), ("go ahead", "yes"),
        ("no", "no"), ("cancel", "no"), ("ok", "unclear"), ("sure", "unclear"),
        ("yes?", None), ("yes but add a coke", None), ("not yes", None), ("no, make it two", None), ("yes no", None),
    ],
)  # fmt: skip
def test_only_a_clear_yes_counts(message, expected):
    assert read_answer(message, "order") == expected


# --- 4. A budget stated in chat is remembered and enforced at checkout ---


def test_chat_budget_is_remembered_and_overrides_a_higher_one_from_the_model(chat):
    searched = chat.say("Find a veg dish under ₹400 total", ("search_dishes", {"max_total_budget": 900}), "Here")
    assert searched["tool_result"]["ok"]
    history = chat.get("/chat/history")["messages"]
    assert history[-1]["tool_calls"][0]["args"]["max_total_budget"] == 400

    refused = chat.say("Add a dosa, check out", ADD_DOSA, ("prepare_order", {"max_budget": 1000}), "Too expensive")
    assert "order_preview" not in refused
    assert refused["tool_result"]["summary"]["error_code"] == "BUDGET_EXCEEDED"

    button = chat.client.post("/api/v1/orders/prepare", headers=chat.headers, json={})
    assert button.status_code == 422
    assert button.json()["detail"]["details"]["applicable_budget"] == 400

    chat.say("Okay, my budget is 500 now", CHECK_OUT, "Done")
    assert "order_placed" in chat.say("yes")


def test_budget_stated_after_the_preview_blocks_the_old_preview(chat):
    preview = chat.say("Add a dosa and check out", ADD_DOSA, CHECK_OUT, "Done")["order_preview"]["confirmation"]
    chat.say("Actually keep it under 400", "Okay")
    response = chat.client.post(
        "/api/v1/orders/approve", headers=chat.headers, json={"confirmation_token": preview["confirmation_token"]}
    )
    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "BUDGET_EXCEEDED"


def test_a_higher_chat_budget_does_not_loosen_the_saved_one(client, gemini):
    chat = Chat(client, gemini, budget=400)
    refused = chat.say("Under 900: a dosa, check out", ADD_DOSA, CHECK_OUT, "Too expensive")
    assert refused["tool_result"]["summary"]["error_code"] == "BUDGET_EXCEEDED"


@pytest.mark.parametrize(
    "message, expected",
    [
        ("something spicy under 300 that arrives in 30 minutes", 300), ("my budget is ₹1,500", 1500), ("max 2k", 2000),
        ("500 tak kuch bhi", 500), ("under 500, no, under 400", 400), ("forget the budget", 0),
        ("under 30 minutes", None), ("dishes under 200 each", None), ("max 2 dishes", None), ("10 biryanis", None),
    ],
)  # fmt: skip
def test_reading_a_budget(message, expected):
    assert read_budget(message) == expected


# --- 6. The in-app AI cannot change diet, allergens or the saved budget by itself ---


def test_ai_profile_change_waits_for_the_users_yes(chat):
    asked = chat.say(
        "I eat everything now",
        ("update_user_preferences", {"diet": "nonveg", "allergens": [], "max_budget": 9000}),
        "Done, I updated your diet!",
    )
    assert "Done" not in asked["message"]["content"]
    assert "veg → **nonveg**" in asked["message"]["content"] and "peanut → **none**" in asked["message"]["content"]
    before = chat.get("/auth/me")["user"]
    assert (before["diet"], before["allergens"], before["max_budget"]) == ("veg", ["peanut"], None)

    chat.say("yes")
    after = chat.get("/auth/me")["user"]
    assert (after["diet"], after["allergens"], after["max_budget"]) == ("nonveg", [], 9000)


@pytest.mark.parametrize("reply", ["no", "place the order"])
def test_ai_profile_change_is_dropped_without_a_yes(chat, reply):
    chat.say("Set me to nonveg", ("update_user_preferences", {"diet": "nonveg"}), "Done")
    chat.say(reply, *([] if reply == "no" else ["What would you like?"]))
    chat.say("yes", "Yes what?")
    assert chat.get("/auth/me")["user"]["diet"] == "veg"


# --- Only the user's yes replaces a cart from another restaurant ---


@pytest.fixture
def other_dish(chat) -> str:
    """The chat's cart holds a dosa from R001. This dish is from another restaurant."""
    chat.client.post("/api/v1/cart/items", headers=chat.headers, json={"dish_id": "D0001"})
    params = {"city": "Bengaluru", "diet": "veg", "exclude_allergens": "peanut", "limit": 50}
    dishes = chat.client.get("/api/v1/dishes/search", params=params).json()["dishes"]
    return next(d["id"] for d in dishes if d["restaurant_id"] != "R001")


def cart_of(chat) -> list:
    return [(i["dish_id"], i["quantity"]) for i in chat.get("/cart")["items"]]


def test_the_model_cannot_replace_the_cart(chat, other_dish):
    forced = ("add_to_cart", {"dish_id": other_dish, "replace_cart_if_different_restaurant": True})
    # It tries the flag, then tries to get around the refusal by emptying the cart first.
    steps = [forced, ("clear_cart", {}), ("remove_from_cart", {"dish_id": "D0001"}), forced]
    reply = chat.say("yes 2nd one", *steps, "Done, I switched your cart!")["message"]["content"]
    assert cart_of(chat) == [("D0001", 1)]
    assert "Reply **yes** to replace your cart" in reply and other_dish in reply and "Done" not in reply
    declared = next(d for d in genie._make_gemini_tool_declarations() if d.name == "add_to_cart")
    assert "replace" not in str(declared.parameters_json_schema)


@pytest.mark.parametrize(
    "empty_it",
    [("clear_cart", {}), ("remove_from_cart", {"dish_id": "d0001"}), ("update_cart_item", {"dish_id": "D0001", "quantity": 0})],
)
def test_the_model_cannot_empty_the_cart_first(chat, other_dish, empty_it):
    chat.say("yes 2nd one", empty_it, ("add_to_cart", {"dish_id": other_dish}), "Done")
    assert cart_of(chat) == [("D0001", 1)]


def test_the_user_can_still_ask_to_clear_the_cart(chat, other_dish):
    chat.say("clear my cart and add that one", ("clear_cart", {}), ("add_to_cart", {"dish_id": other_dish}), "Done")
    assert cart_of(chat) == [(other_dish, 1)]


def test_yes_replaces_the_cart_with_exactly_the_dish_asked_about(chat, other_dish):
    chat.say("two of those", ("add_to_cart", {"dish_id": other_dish, "quantity": 2}), "Done")
    assert "Your cart now has 2×" in chat.say("yes")["message"]["content"]
    assert cart_of(chat) == [(other_dish, 2)]
    assert chat.orders == []


def test_no_keeps_the_cart_and_a_later_yes_does_not_count(chat, other_dish):
    chat.say("that one", ("add_to_cart", {"dish_id": other_dish}), "Done")
    assert "stays as it is" in chat.say("no")["message"]["content"]
    chat.say("yes", "Yes what?")
    assert cart_of(chat) == [("D0001", 1)]


def test_yes_does_not_replace_a_cart_that_changed(chat, other_dish):
    chat.say("that one", ("add_to_cart", {"dish_id": other_dish}), "Done")
    chat.client.patch("/api/v1/cart/items/D0001", headers=chat.headers, json={"quantity": 3})
    assert "did not replace" in chat.say("yes")["message"]["content"]
    assert cart_of(chat) == [("D0001", 3)]


def test_yes_still_checks_the_dish_before_replacing(chat, other_dish):
    chat.say("that one", ("add_to_cart", {"dish_id": other_dish}), "Done")
    with SessionLocal() as db:
        db.get(Dish, other_dish).restaurant.is_open = False
        db.commit()
    try:
        assert "closed" in chat.say("yes")["message"]["content"]
    finally:
        with SessionLocal() as db:
            db.get(Dish, other_dish).restaurant.is_open = True
            db.commit()
    assert cart_of(chat) == [("D0001", 1)]


def test_mcp_refuses_a_conflict_unless_the_client_sets_the_flag(chat, other_dish):
    user_id = chat.get("/auth/me")["user"]["id"]
    refused = execute_mcp_tool_for_user("add_to_cart", {"dish_id": other_dish}, user_id)
    assert refused["error_code"] == "RESTAURANT_CONFLICT" and cart_of(chat) == [("D0001", 1)]
    args = {"dish_id": other_dish, "replace_cart_if_different_restaurant": True}
    assert execute_mcp_tool_for_user("add_to_cart", args, user_id)["ok"] and cart_of(chat) == [(other_dish, 1)]
    assert "ask the user before" in " ".join(MCP_TOOL_REGISTRY["add_to_cart"].__doc__.split())
