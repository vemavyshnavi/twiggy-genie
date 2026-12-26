"""Chat keeps the stated delivery time, and shows only dish details that a tool returned."""

import re
import sqlite3

import pytest
from sqlalchemy import create_engine, inspect

from app.agent.intent import read_budget, read_time_limit
from app.db import seed
from app.db.models import Dish
from app.db.session import SessionLocal
from app.services.geo import calculate_eta_minutes, get_city_defaults
from tests.test_chat_checkout import CHECK_OUT, Chat, client, gemini  # noqa: F401  (fixtures)

BENGALURU = get_city_defaults("Bengaluru")[:2]
SEARCH = ("search_dishes", {"min_spice": 3})


@pytest.fixture
def chat(client, gemini):  # noqa: F811
    return Chat(client, gemini)


def slow_and_fast(chat) -> tuple[dict, dict]:
    """Two dishes this user can order: one takes over 30 minutes, one does not."""
    found = chat.client.get(
        "/api/v1/dishes/search",
        params={"city": "Bengaluru", "diet": "veg", "exclude_allergens": "peanut", "limit": 50},
    ).json()["dishes"]
    # The public search has no address, so it uses the city centre, as this user does.
    return next(d for d in found if d["eta_minutes"] > 30), next(d for d in found if d["eta_minutes"] <= 30)


def last_args(chat) -> list[dict]:
    return [call["args"] for call in chat.get("/chat/history")["messages"][-1]["tool_calls"]]


# --- 1. The delivery time limit ---


@pytest.mark.parametrize(
    "message, expected",
    [
        ("order something spicy under 300 that arrives in 30 minutes, no peanuts", 30), ("under 25 mins", 25),
        ("within half an hour", 30), ("in an hour", 60), ("max 1.5 hours", 90), ("30-40 min delivery", 40),
        ("30 minute tak kuch bhi", 30), ("in 30 minutes, no, in 45 minutes", 45), ("40 minutes", 40),
        ("35 minutes is fine", 35), ("relax the delivery time to 40 minutes", 40), ("no time limit", 0),
        ("relax the delivery time", 0), ("something under 300", None), ("dosa in 2 plates", None),
        ("I ordered 30 minutes ago", None), ("yes 2nd one", None),
    ],
)  # fmt: skip
def test_reading_a_time_limit(message, expected):
    assert read_time_limit(message) == expected


def test_one_message_can_hold_both_limits():
    message = "something spicy under 300 that arrives in 30 minutes"
    assert (read_budget(message), read_time_limit(message)) == (300, 30)


def test_time_limit_is_remembered_in_search_and_the_model_cannot_loosen_it(chat):
    chat.say("something spicy in 30 minutes", SEARCH, ("search_dishes", {"max_eta_minutes": 35}), "Here")
    assert [args["max_eta_minutes"] for args in last_args(chat)] == [30, 30]
    chat.say("show me other food", ("search_dishes", {"max_eta_minutes": 90}), "Here")
    assert last_args(chat)[0]["max_eta_minutes"] == 30


def test_endless_searching_still_ends_with_the_dishes_found(chat):
    """In the live retest the model repeated its search until the step limit and the user saw no dishes."""
    reply = chat.say("something spicy in 40 minutes", *[SEARCH] * 8)["message"]["content"]
    assert reply.startswith("Here is what I found:")
    assert_every_dish_is_real(reply)


def test_time_limit_blocks_a_slow_dish_at_add(chat):
    slow, fast = slow_and_fast(chat)
    chat.say("I need it in 30 minutes", "What would you like?")

    refused = chat.say("add it", ("add_to_cart", {"dish_id": slow["id"]}), "That one is too slow.")
    assert refused["tool_result"]["summary"]["error_code"] == "DELIVERY_TOO_SLOW"
    assert chat.get("/cart")["items"] == []

    # The menu page follows the same limit.
    response = chat.client.post("/api/v1/cart/items", headers=chat.headers, json={"dish_id": slow["id"]})
    assert response.json()["detail"]["code"] == "DELIVERY_TOO_SLOW"

    chat.say("the quick one then", ("add_to_cart", {"dish_id": fast["id"]}), "Added.")
    assert [i["dish_id"] for i in chat.get("/cart")["items"]] == [fast["id"]]


def test_time_limit_blocks_checkout_until_the_user_relaxes_it(chat):
    slow, _ = slow_and_fast(chat)
    shown = chat.say("Add it, check out", ("add_to_cart", {"dish_id": slow["id"]}), CHECK_OUT, "Done")
    token = shown["order_preview"]["confirmation"]["confirmation_token"]

    refused = chat.say("It must arrive in 30 minutes", CHECK_OUT, "Too slow")
    assert refused["tool_result"]["summary"]["error_code"] == "DELIVERY_TOO_SLOW"
    # Neither the web checkout nor the older preview gets around it.
    prepare = chat.client.post("/api/v1/orders/prepare", headers=chat.headers, json={})
    approve = chat.client.post("/api/v1/orders/approve", headers=chat.headers, json={"confirmation_token": token})
    assert [r.json()["detail"]["code"] for r in (prepare, approve)] == ["DELIVERY_TOO_SLOW"] * 2

    chat.say(f"{slow['eta_minutes']} minutes is fine", CHECK_OUT, "Done")
    assert "order_placed" in chat.say("yes")
    # The limit was for that order only.
    chat.say("find food", ("search_dishes", {}), "Here")
    assert "max_eta_minutes" not in last_args(chat)[0]


def test_when_nothing_matches_the_server_asks_which_limit_to_relax(chat):
    searches = [("search_dishes", {"query": "biryani", "max_eta_minutes": m}) for m in (12, 60)]
    reply = chat.say("biryani in 12 minutes under 900", *searches, "Here is a great biryani!")["message"]["content"]
    assert "Which limit should I relax?" in reply and "**Delivery time**" in reply
    assert "great biryani" not in reply and "12 minutes" in reply

    minutes = int(reply.split("reply **")[1].split(" ")[0])
    found = chat.say(f"{minutes} minutes is fine", ("search_dishes", {"query": "biryani"}), "Here")
    assert found["tool_result"]["summary"]["count"] > 0


def test_a_menu_cannot_show_dishes_over_the_limits(chat):
    """In the evals, "a dessert under 150" showed ₹100 desserts from a menu. Their totals were above ₹150."""
    shown = chat.say("dosa under 450 in 45 minutes", ("get_menu", {"restaurant_id": "R001"}), "Here")
    dishes = chat.get("/chat/history")["messages"][-1]["tool_calls"][0]["dishes"]
    assert 0 < len(dishes) == shown["tool_result"]["summary"]["returned_count"]
    assert all(dish["total"] <= 450 and dish["eta"] <= 45 for dish in dishes)

    steps = [("search_dishes", {"cuisine": "Desserts"}), ("get_menu", {"restaurant_id": "R001"})]
    reply = chat.say("a dessert under 100", *steps, "Try [[D0001]]!")["message"]["content"]
    assert "Which limit should I relax?" in reply and "D0001" not in reply


def test_nothing_to_relax_when_the_limits_are_not_the_reason(chat):
    reply = chat.say("sushi in 30 minutes", ("search_dishes", {"query": "sushi"}), "There is no sushi here.")
    assert reply["message"]["content"] == "There is no sushi here."


def test_existing_database_gets_the_new_column(tmp_path, monkeypatch):
    path = tmp_path / "old.db"
    with sqlite3.connect(path) as old:
        old.execute("CREATE TABLE chat_states (id INTEGER PRIMARY KEY, user_id INTEGER, max_budget FLOAT)")
        old.execute("INSERT INTO chat_states VALUES (1, 7, 300)")
    old.close()
    engine = create_engine(f"sqlite:///{path.as_posix()}")
    monkeypatch.setattr(seed, "engine", engine)
    seed._add_missing_columns()
    seed._add_missing_columns()  # safe to run at every start
    assert "max_eta_minutes" in {c["name"] for c in inspect(engine).get_columns("chat_states")}
    with engine.connect() as connection:
        assert connection.exec_driver_sql("SELECT * FROM chat_states").all() == [(1, 7, 300.0, None)]
    engine.dispose()


# --- 2. Dish details come from tool results ---


def search_results(chat) -> list[dict]:
    """What the search tool gives this user, in order."""
    return chat.client.get(
        "/api/v1/dishes/search",
        params={"city": "Bengaluru", "diet": "veg", "exclude_allergens": "peanut", "min_spice": 3, "limit": 15},
    ).json()["dishes"]


def assert_every_dish_is_real(reply: str) -> None:
    shown = re.findall(r"\*\*(.+?)\*\* \(`(D\d{4})`\) at (.+?): ₹(\d+), .*?(\d+) min", reply)
    assert shown and len(shown) == len(re.findall(r"D\d{4}", reply))
    with SessionLocal() as db:
        for name, dish_id, restaurant, price, minutes in shown:
            dish = db.get(Dish, dish_id)
            eta = calculate_eta_minutes(dish.prep_minutes, dish.restaurant.lat, dish.restaurant.lng, *BENGALURU)
            assert (dish.name, dish.restaurant.name) == (name, restaurant)
            assert (round(dish.price), eta["eta_minutes"]) == (int(price), int(minutes))


def test_a_marker_becomes_the_real_dish(chat):
    dish = search_results(chat)[1]
    reply = chat.say("spicy", SEARCH, f"Try this:\n1. [[{dish['id']}]]\n\nShall I add it?")["message"]["content"]
    assert f"1. **{dish['name']}** (`{dish['id']}`) at {dish['restaurant_name']}: ₹{dish['price']:.0f}" in reply
    assert f"{dish['eta_minutes']} min" in reply and reply.endswith("Shall I add it?")


def test_the_wrong_id_from_the_real_chat_is_never_shown(chat):
    """Genie listed Pani Puri as D0707, which is Idli Sambar in another city."""
    with SessionLocal() as db:
        assert db.get(Dish, "D0707").name.startswith("Idli Sambar")
    good = search_results(chat)[0]
    text = (
        "1. **Pani Puri (Regular)** (ID: D0707)\n   - Price: ₹92\n   - ETA: 29 minutes\n"
        f"2. **{good['name']}** (ID: {good['id']}): ₹{good['price']:.0f}\n\nWhich one?"
    )
    reply = chat.say("spicy", SEARCH, text)["message"]["content"]
    assert "D0707" not in reply and f"(`{good['id']}`)" in reply
    assert_every_dish_is_real(reply)


@pytest.mark.parametrize(
    "line",
    [
        "- **{name}** ({id}): ₹1",  # wrong price
        "- **{name}** ({id}), arrives in 7 minutes",  # wrong time
        "- **Gulab Jamun** ({id})",  # wrong name for this ID
        "- **{name}** ({id}) at {other_place}",  # wrong restaurant
        "- **{name}**: ₹1",  # no ID, wrong price
        "- **{name}** ({id})\n   - Price: ₹1",  # wrong detail below the dish
        "- **{name}** ({id})\n   - ETA: 7 min",
        "- Dragon Roll: ₹{price}",  # a dish that does not exist
        "You could also try Gulab Jamun.",  # a real dish that no tool returned
        "- [[D9999]]",
    ],
)
def test_details_that_do_not_match_the_tools_are_replaced(chat, line):
    dish = search_results(chat)[0]
    other = next(d["restaurant_name"] for d in search_results(chat) if d["restaurant_id"] != dish["restaurant_id"])
    line = line.format(name=dish["name"], id=dish["id"], price=int(dish["price"]), other_place=other)
    reply = chat.say("spicy", SEARCH, f"How about:\n{line}")["message"]["content"]
    assert line not in reply and reply.startswith("Here is what I found:")
    assert_every_dish_is_real(reply)
    assert f"(`{dish['id']}`)" in reply


def test_correct_details_and_plain_talk_are_left_alone(chat):
    dish = search_results(chat)[0]
    text = (
        f"Within your ₹900 budget:\n- **{dish['name']}** ({dish['id']}): ₹{dish['price']:.0f}\n"
        f"   - ETA: {dish['eta_minutes']} minutes\n\nOrders above ₹2,000 need a second yes."
    )
    assert chat.say("spicy under 900", SEARCH, text)["message"]["content"] == text


def test_dishes_from_earlier_messages_can_still_be_named(chat):
    dish = search_results(chat)[0]
    chat.say("spicy", SEARCH, f"1. [[{dish['id']}]]")
    reply = chat.say("tell me more", f"[[{dish['id']}]] is a good choice.")["message"]["content"]
    assert reply == f"{dish['name']} ({dish['id']}) is a good choice."


def test_invented_dish_without_any_search_is_not_shown(chat):
    reply = chat.say("hi", "Try the Gulab Jamun (D0500) for ₹90!")["message"]["content"]
    assert "Gulab" not in reply and "₹" not in reply


def test_refusing_a_dish_the_user_named_is_allowed(chat):
    text = "I cannot add prawn curry because of your diet."
    assert chat.say("I want prawn curry", text)["message"]["content"] == text


def test_wrong_total_after_a_cart_change_is_replaced_by_the_real_cart(chat):
    reply = chat.say("add a dosa", ("add_to_cart", {"dish_id": "D0001"}), "Added! Your total is ₹350.")
    assert "₹350" not in reply["message"]["content"] and "₹433.87" in reply["message"]["content"]


# --- 5. The saved budget is a limit, and the page says so ---


def test_profile_page_calls_the_saved_budget_a_limit(client, gemini):  # noqa: F811
    from tests.conftest import BACKEND_DIR

    page = (BACKEND_DIR.parent / "frontend/src/components/ProfileMcpView.tsx").read_text(encoding="utf-8")
    assert "Saved Budget Limit" in page and "Budget Warning" not in page
    limited = Chat(client, gemini, budget=400)
    limited.say("add a dosa", ("add_to_cart", {"dish_id": "D0001"}), "Added.")
    response = limited.client.post("/api/v1/orders/prepare", headers=limited.headers, json={})
    assert response.json()["detail"]["code"] == "BUDGET_EXCEEDED"
