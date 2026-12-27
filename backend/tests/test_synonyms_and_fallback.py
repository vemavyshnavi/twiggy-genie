"""Everyday allergen and city words, and the cart messages understood without Gemini (no API key in tests)."""

import json
import re

import pytest
from fastapi.testclient import TestClient

from app.db.models import Dish, User
from app.db.seed import seed_database
from app.db.session import Base, SessionLocal, engine
from app.guardrails.safety import normalize_allergens
from app.main import app


@pytest.fixture(scope="module", autouse=True)
def database():
    Base.metadata.create_all(bind=engine)
    with SessionLocal() as db:
        seed_database(db)
    yield
    engine.dispose()  # test_twiggy.py deletes this file next, which Windows refuses while it is open


@pytest.fixture(scope="module")
def client():
    return TestClient(app)


@pytest.mark.parametrize(
    "words, allergen",
    [
        ("shellfish|shell fish|crab|crabs|Prawns|shrimp|lobster|squid", "shellfish"),
        ("fish|fishes|fish allergy", "fish"),
        ("cashew|cashews|cashew nuts|almond|walnuts|pistachio|kaju|badam|tree nuts|tree-nut", "tree_nut"),
        ("paneer|cheese|curd|butter|ghee|yogurt|milk products", "dairy"),
        ("groundnuts|ground nut|peanut allergy", "peanut"),
        ("maida|wheat", "gluten"),
        ("tofu|soya", "soy"),
        ("eggs", "egg"),
    ],
)
def test_everyday_words_mean_the_catalogue_allergen(words, allergen):
    for word in words.split("|"):
        assert normalize_allergens([word]) == [allergen], word


def _user(client, city="Bengaluru", allergens=(), diet="nonveg") -> dict:
    body = {"diet": diet, "allergens": list(allergens), "city": city, "budget": 3000}
    response = client.post("/api/eval/token", json=body)
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['token']}"}


def _say(client, headers, message) -> str:
    response = client.post("/api/v1/chat/stream", headers=headers, json={"message": message})
    events = [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")]
    return next(e for e in events if e["type"] == "message")["content"]


def _cart(client, headers) -> list[tuple[str, int]]:
    return [(i["dish_id"], i["quantity"]) for i in client.get("/api/v1/cart", headers=headers).json()["items"]]


def _listed(reply: str) -> list[str]:
    return list(dict.fromkeys(re.findall(r"\bD\d{4}\b", reply)))


@pytest.mark.parametrize("old, new", [("Bangalore", "Bengaluru"), ("bombay", "Mumbai"), ("MADRAS", "Chennai")])
def test_old_city_names_in_eval_token_signup_and_profile(client, old, new):
    profile = client.get("/api/v1/auth/me", headers=_user(client, city=old)).json()
    assert profile.get("user", profile)["city"] == new

    body = {"email": f"{old.lower()}@example.com", "name": "A", "password": "secret123", "city": old,
            "allergens": ["paneer", "cashews"]}  # fmt: skip
    user = client.post("/api/v1/auth/register", json=body).json()["user"]
    assert user["city"] == new and user["allergens"] == ["dairy", "tree_nut"]


def test_add_by_position_make_it_two_and_remove_it(client):
    headers = _user(client)
    ids = _listed(_say(client, headers, "show me biryani"))
    assert len(ids) > 1

    _say(client, headers, "add the second one")
    assert _cart(client, headers) == [(ids[1], 1)]
    _say(client, headers, "make it two")
    assert _cart(client, headers) == [(ids[1], 2)]
    _say(client, headers, "please remove it")
    assert _cart(client, headers) == []


@pytest.mark.parametrize(
    "message", ["add it", "add the fifth one please, or maybe not", "don't add the first one", "add something"]
)
def test_unclear_messages_change_nothing(client, message):
    headers = _user(client)
    _say(client, headers, "show me biryani")
    _say(client, headers, message)
    assert _cart(client, headers) == []


def test_remove_and_quantity_ask_which_of_two(client):
    headers = _user(client)
    with SessionLocal() as db:
        first = db.query(Dish).filter(Dish.id == "D0001").one()
        second = db.query(Dish).filter(Dish.restaurant_id == first.restaurant_id, Dish.id != first.id).first().id
    _say(client, headers, "add D0001")
    _say(client, headers, f"add {second}")
    before = _cart(client, headers)
    assert len(before) == 2
    for message in ("remove it", "make it two"):
        assert "Which one" in _say(client, headers, message)
        assert _cart(client, headers) == before


def test_adding_by_position_keeps_the_allergen_check(client):
    """The list was shown before the allergy was saved."""
    headers = _user(client)
    ids = _listed(_say(client, headers, "show me paneer"))
    client.patch("/api/v1/auth/me", headers=headers, json={"allergens": ["paneer"]}).raise_for_status()
    reply = _say(client, headers, "add the first one")
    assert ids and "did not change your cart" in reply
    assert _cart(client, headers) == []


def test_swap_for_less_spicy_is_safe_and_keeps_the_quantity(client):
    headers = _user(client, allergens=["cashew"])
    with SessionLocal() as db:
        spicy = next(
            d for d in db.query(Dish).filter(Dish.spice_level >= 3).order_by(Dish.id)
            if d.restaurant.city == "Bengaluru" and d.restaurant.is_open and "tree_nut" not in d.allergens
        )  # fmt: skip
        dish_id, spice = spicy.id, spicy.spice_level
    _say(client, headers, f"add {dish_id}")
    _say(client, headers, "make it two")

    reply = _say(client, headers, "swap for less spicy")
    if "swap it for the first one" in reply:
        _say(client, headers, "swap it for the first one")

    [(new_id, quantity)] = _cart(client, headers)
    with SessionLocal() as db:
        new = db.query(Dish).filter(Dish.id == new_id).one()
        assert new.spice_level < spice and "tree_nut" not in new.allergens and quantity == 2


def test_checkout_and_where_is_my_order(client):
    headers = _user(client)
    assert "no orders" in _say(client, headers, "where is my order?")
    _say(client, headers, "add D0001")
    assert "Reply **yes**" in _say(client, headers, "checkout")
    _say(client, headers, "yes")
    assert "placed" in _say(client, headers, "where is my order?")


def test_allergy_told_in_chat_is_saved_only_after_yes(client):
    headers = _user(client)
    assert "Should I change" in _say(client, headers, "I am allergic to seafood and cashews")

    def saved():
        with SessionLocal() as db:
            token_user = client.get("/api/v1/auth/me", headers=headers).json()
            return token_user.get("user", token_user)["allergens"]

    assert saved() == []
    _say(client, headers, "yes")
    assert saved() == ["shellfish", "fish", "tree_nut"]
    assert "can't add" in _say(client, headers, "I want crab curry")


@pytest.mark.parametrize("word, blocked", [("fish", True), ("seafood", True), ("shellfish", False)])
def test_fish_named_dishes_are_blocked_for_fish_and_seafood_only(client, word, blocked):
    with SessionLocal() as db:
        fish = next(d for d in db.query(Dish).filter(Dish.name == "Fish Fry") if d.restaurant.is_open)
        dish_id, restaurant_id, city = fish.id, fish.restaurant_id, fish.restaurant.city
        assert not fish.allergens  # the catalogue has no tag for it
    headers = _user(client, city=city, allergens=[word])

    added = client.post("/api/v1/cart/items", headers=headers, json={"dish_id": dish_id, "quantity": 1})
    assert (added.status_code == 422) == blocked, added.text
    assert bool(_cart(client, headers)) != blocked
    found = client.get(f"/api/v1/restaurants/{restaurant_id}/menu?exclude_allergens={word}").json()
    assert (dish_id not in [d["id"] for d in found["dishes"]]) == blocked


def test_seafood_means_shellfish_and_fish():
    assert normalize_allergens(["seafood"]) == normalize_allergens(["Sea Food"]) == ["shellfish", "fish"]


def test_fish_allergy_saved_after_adding_blocks_checkout(client):
    with SessionLocal() as db:
        fish = next(d for d in db.query(Dish).filter(Dish.name == "Fish Fry") if d.restaurant.is_open)
        dish_id, city = fish.id, fish.restaurant.city
    headers = _user(client, city=city)
    _say(client, headers, f"add {dish_id}")
    client.patch("/api/v1/auth/me", headers=headers, json={"allergens": ["fish"]}).raise_for_status()
    assert "can't check out" in _say(client, headers, "checkout")
