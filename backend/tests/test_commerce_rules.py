"""Restaurant filters, opening hours, delivery city, demo accounts and typed MCP results."""

import json
from datetime import datetime, time

import httpx
import jsonschema
import pytest
from fastapi.testclient import TestClient
from mcp.client.session import ClientSession
from mcp.client.streamable_http import streamable_http_client

from app.config import Settings, settings
from app.db.models import Dish, Restaurant, User
from app.db.seed import seed_database
from app.db.session import SessionLocal, engine
from app.main import app
from app.mcp_server import execute_mcp_tool_for_user
from app.services import hours

LATE_NIGHT_HOURS = "18:00-02:00"


@pytest.fixture(scope="module")
def client():
    with SessionLocal() as db:
        seed_database(db)
    yield TestClient(app)  # no lifespan: the MCP session manager can only start once per process
    engine.dispose()


def _user(client: TestClient, city: str = "Bengaluru", diet: str = "nonveg") -> tuple[dict, int]:
    body = {"diet": diet, "allergens": [], "city": city}
    headers = {"Authorization": f"Bearer {client.post('/api/eval/token', json=body).json()['token']}"}
    return headers, client.get("/api/v1/auth/me", headers=headers).json()["user"]["id"]


def _set_time(monkeypatch, clock: str) -> None:
    now = datetime.combine(datetime(2026, 12, 26), time.fromisoformat(clock), tzinfo=hours.INDIA_TIME)
    monkeypatch.setattr(hours, "india_now", lambda: now)


def _dish_in(**restaurant) -> tuple[str, str]:
    with SessionLocal() as db:
        dish = db.query(Dish).join(Restaurant).filter_by(**restaurant).order_by(Dish.id).first()
        return dish.id, dish.restaurant_id


# --- 2. MCP tools return typed output schemas ---


@pytest.mark.asyncio
async def test_mcp_client_gets_typed_results_from_every_required_tool(live_server):
    body = {"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 1000}
    token = httpx.post(f"{live_server}/api/eval/token", json=body).json()["token"]
    async with (
        httpx.AsyncClient(headers={"Authorization": f"Bearer {token}"}, timeout=30) as http_client,
        streamable_http_client(f"{live_server}/mcp", http_client=http_client) as (read, write),
        ClientSession(read, write) as session,
    ):
        await session.initialize()
        schemas = {tool.name: tool.output_schema for tool in (await session.list_tools()).tools}
        assert all(schema and "ok" in schema["required"] for schema in schemas.values())

        async def call(name: str, field: str, **args) -> dict:
            result = await session.call_tool(name, args)
            data = result.structured_content
            jsonschema.validate(data, schemas[name])
            assert field in schemas[name]["properties"]
            assert data == json.loads(result.content[0].text), "the schema is missing a field"
            return data

        assert (await call("search_restaurants", "restaurants", veg=True, max_price=150))["count"] > 0
        assert (await call("get_menu", "dishes", restaurant_id="R001"))["returned_count"] > 0
        assert (await call("add_to_cart", "cart", dish_id="D0001"))["cart"]["item_count"] == 1
        assert (await call("view_cart", "cart"))["cart"]["total"] == 433.87
        preview = await call("preview_order", "confirmation_id")
        order = (await call("place_order", "order", confirmation_id=preview["confirmation_id"]))["order"]
        assert (await call("track_order", "order", order_id=order["id"]))["order"]["status"] == "PLACED"
        assert (await call("cancel_order", "order", order_id=order["id"]))["order"]["status"] == "CANCELLED"

        refused = await call("place_order", "error_code", confirmation_id=preview["confirmation_id"])
        assert (refused["ok"], refused["error_code"]) == (False, "TOKEN_USED")


# --- 3. Veg and price filters ---


def _cheapest_dish_is_not_veg() -> tuple[str, float, float]:
    """A restaurant id with its cheapest price overall and its cheapest veg price."""
    with SessionLocal() as db:
        for restaurant in db.query(Restaurant).order_by(Restaurant.id):
            cheapest = min(d.price for d in restaurant.dishes)
            cheapest_veg = min(d.price for d in restaurant.dishes if d.veg_type == "veg")
            if cheapest < cheapest_veg:
                return restaurant.id, cheapest, cheapest_veg
    pytest.fail("the dataset has no restaurant whose cheapest dish is not veg")


def test_restaurant_search_by_veg_and_price(client):
    restaurant_id, cheapest, cheapest_veg = _cheapest_dish_is_not_veg()
    _, user_id = _user(client)

    def found(**filters) -> bool:
        params = {"query": restaurant_id, **filters}
        with SessionLocal() as db:
            params["city"] = db.get(Restaurant, restaurant_id).city
        api = client.get("/api/v1/restaurants", params=params).json()["restaurants"]
        mcp = execute_mcp_tool_for_user("search_restaurants", params, user_id)["restaurants"]
        assert [r["id"] for r in api] == [r["id"] for r in mcp]
        return bool(api)

    assert found(max_price=cheapest)
    assert not found(max_price=cheapest - 0.01)
    assert not found(max_price=cheapest, veg=True)  # the cheap dish is not veg, and the veg dish is not that cheap
    assert found(max_price=cheapest_veg, veg=True)


# --- 5. Demo button ---


def test_each_demo_visitor_gets_a_fresh_account_without_a_password(client, monkeypatch):
    monkeypatch.setattr(settings, "app_env", "production")
    first, second = (client.post("/api/v1/auth/demo") for _ in range(2))
    assert first.status_code == second.status_code == 201
    assert first.json()["user"]["id"] != second.json()["user"]["id"]
    assert "password" not in first.text

    headers = {"Authorization": f"Bearer {first.json()['access_token']}"}
    assert client.get("/api/v1/cart", headers=headers).json()["items"] == []
    for password in ("", "!", "Twiggy@2026"):
        login = {"email": first.json()["user"]["email"], "password": password}
        assert client.post("/api/v1/auth/login", json=login).status_code == 401
    old_login = {"email": "demo@twiggy.in", "password": "Twiggy@2026"}
    assert client.post("/api/v1/auth/login", json=old_login).status_code == 401


def test_demo_accounts_are_limited_per_hour(client, monkeypatch):
    with SessionLocal() as db:
        existing = db.query(User).filter(User.email.like("demo%@twiggy.local")).count()
    monkeypatch.setattr(settings, "demo_users_per_hour", existing + 1)
    assert client.post("/api/v1/auth/demo").status_code == 201
    assert client.post("/api/v1/auth/demo").status_code == 429


# --- 6. Opening hours, city, manual advancing ---


@pytest.mark.parametrize(
    "open_hours, clock, is_open",
    [
        ("10:00-23:00", "09:59", False), ("10:00-23:00", "10:00", True), ("10:00-23:00", "22:59", True),
        ("10:00-23:00", "23:00", False), (LATE_NIGHT_HOURS, "17:59", False), (LATE_NIGHT_HOURS, "18:00", True),
        (LATE_NIGHT_HOURS, "00:30", True), (LATE_NIGHT_HOURS, "01:59", True), (LATE_NIGHT_HOURS, "02:00", False),
        ("unknown", "12:00", False),
    ],
)  # fmt: skip
def test_open_hours_including_past_midnight(open_hours, clock, is_open):
    assert hours.within_open_hours(open_hours, time.fromisoformat(clock)) is is_open


def test_india_time_does_not_depend_on_the_server_clock(monkeypatch):
    monkeypatch.undo()
    now = hours.india_now()
    assert now.utcoffset().total_seconds() == 5.5 * 3600


def test_opening_hours_are_not_enforced_by_default(monkeypatch):
    monkeypatch.delenv("ENFORCE_OPENING_HOURS")
    assert Settings(_env_file=None).enforce_opening_hours is False


def test_d0001_can_be_ordered_at_2am_by_default(client, monkeypatch):
    _, user_id = _user(client)
    _set_time(monkeypatch, "02:00")
    assert execute_mcp_tool_for_user("add_to_cart", {"dish_id": "D0001"}, user_id)["ok"]
    preview = execute_mcp_tool_for_user("preview_order", {}, user_id)
    assert execute_mcp_tool_for_user("place_order", {"confirmation_id": preview["confirmation_id"]}, user_id)["ok"]


@pytest.mark.parametrize("enforce", [False, True])
def test_is_open_false_is_always_refused(client, monkeypatch, enforce):
    """At 8 PM, inside every restaurant's opening hours, so only the is_open flag can refuse."""
    monkeypatch.setattr(settings, "enforce_opening_hours", enforce)
    with SessionLocal() as db:
        closed = {r.id: r.city for r in db.query(Restaurant).filter_by(is_open=False)}
    assert len(closed) == 9
    for restaurant_id, city in closed.items():
        dish_id, _ = _dish_in(id=restaurant_id)
        _, user_id = _user(client, city=city)
        result = execute_mcp_tool_for_user("add_to_cart", {"dish_id": dish_id}, user_id)
        assert result.get("error_code") == "RESTAURANT_CLOSED", restaurant_id


@pytest.mark.parametrize("enforce", [False, True])
def test_restaurant_closed_after_the_preview_is_refused(client, monkeypatch, enforce):
    monkeypatch.setattr(settings, "enforce_opening_hours", enforce)
    _, user_id = _user(client)
    execute_mcp_tool_for_user("add_to_cart", {"dish_id": "D0001"}, user_id)
    preview = execute_mcp_tool_for_user("preview_order", {}, user_id)
    try:
        with SessionLocal() as db:
            db.get(Restaurant, "R001").is_open = False
            db.commit()
        for name, args in [("preview_order", {}), ("place_order", {"confirmation_id": preview["confirmation_id"]})]:
            assert execute_mcp_tool_for_user(name, args, user_id)["error_code"] == "RESTAURANT_CLOSED", name
    finally:
        with SessionLocal() as db:
            db.get(Restaurant, "R001").is_open = True
            db.commit()


def test_enforced_hours_block_search_add_preview_and_place(client, monkeypatch):
    monkeypatch.setattr(settings, "enforce_opening_hours", True)
    headers, user_id = _user(client)
    post = lambda path, body: client.post(f"/api/v1{path}", headers=headers, json=body)  # noqa: E731
    open_ids = lambda: {  # noqa: E731
        r["id"] for r in execute_mcp_tool_for_user("search_restaurants", {"open_only": True, "limit": 60}, user_id)["restaurants"]
    }
    assert "R001" in open_ids()
    assert post("/cart/items", {"dish_id": "D0001"}).status_code == 200
    preview = post("/orders/prepare", {}).json()

    _set_time(monkeypatch, "23:00")
    assert "R001" not in open_ids()
    dishes = execute_mcp_tool_for_user("search_dishes", {"limit": 50}, user_id)["dishes"]
    assert all(d["restaurant_id"] != "R001" and d["restaurant_is_open"] for d in dishes)
    placed = execute_mcp_tool_for_user("place_order", {"confirmation_id": preview["confirmation_id"]}, user_id)
    assert placed["error_code"] == "RESTAURANT_CLOSED"
    for path, body in [
        ("/cart/items", {"dish_id": "D0001"}),
        ("/orders/prepare", {}),
        ("/orders/approve", {"confirmation_token": preview["confirmation_token"]}),
    ]:
        response = post(path, body)
        assert (response.status_code, response.json()["detail"]["code"]) == (409, "RESTAURANT_CLOSED"), path


def test_late_night_restaurant_takes_orders_after_midnight(client, monkeypatch):
    monkeypatch.setattr(settings, "enforce_opening_hours", True)
    with SessionLocal() as db:
        city = db.query(Restaurant).filter_by(open_hours=LATE_NIGHT_HOURS).first().city
    dish_id, _ = _dish_in(open_hours=LATE_NIGHT_HOURS, city=city)
    _, user_id = _user(client, city=city)
    _set_time(monkeypatch, "01:30")
    assert execute_mcp_tool_for_user("add_to_cart", {"dish_id": dish_id}, user_id)["ok"]
    preview = execute_mcp_tool_for_user("preview_order", {}, user_id)
    assert execute_mcp_tool_for_user("place_order", {"confirmation_id": preview["confirmation_id"]}, user_id)["ok"]


def test_orders_from_another_city_are_refused(client):
    headers, user_id = _user(client, city="Bengaluru")
    mumbai_dish, _ = _dish_in(city="Mumbai", is_open=True)
    assert execute_mcp_tool_for_user("add_to_cart", {"dish_id": mumbai_dish}, user_id)["error_code"] == "OUT_OF_DELIVERY_AREA"

    assert execute_mcp_tool_for_user("add_to_cart", {"dish_id": "D0001"}, user_id)["ok"]
    preview = execute_mcp_tool_for_user("preview_order", {}, user_id)
    client.patch("/api/v1/auth/me", headers=headers, json={"city": "Mumbai"})
    assert "cannot deliver to Mumbai" in " ".join(client.get("/api/v1/cart", headers=headers).json()["warnings"])
    for name, args in [("preview_order", {}), ("place_order", {"confirmation_id": preview["confirmation_id"]})]:
        assert execute_mcp_tool_for_user(name, args, user_id)["error_code"] == "OUT_OF_DELIVERY_AREA", name


def test_orders_cannot_be_advanced_by_hand(client):
    assert not [route for route in client.get("/openapi.json").json()["paths"] if "advance" in route]


@pytest.mark.parametrize("path", ["/mcp", "/mcp/"])
def test_mcp_post_needs_no_redirect_behind_an_https_proxy(live_server, path):
    body = {"diet": "veg", "allergens": [], "city": "Bengaluru"}
    token = httpx.post(f"{live_server}/api/eval/token", json=body).json()["token"]
    # What Render's proxy sends: HTTPS outside, plain HTTP inside.
    headers = {
        "Host": "twiggy.onrender.com",
        "X-Forwarded-Proto": "https",
        "Accept": "application/json, text/event-stream",
    }
    request = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}

    assert httpx.post(live_server + path, headers=headers, json=request).status_code == 401
    headers["Authorization"] = f"Bearer {token}"
    response = httpx.post(live_server + path, headers=headers, json=request, follow_redirects=False)
    assert response.status_code == 200
    assert "place_order" in {tool["name"] for tool in response.json()["result"]["tools"]}
