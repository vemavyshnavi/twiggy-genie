"""Order status updates pushed to the chat over SSE."""

import asyncio
import json
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app.auth.security import resolve_user_from_token
from app.db.models import Order
from app.db.seed import seed_database
from app.db.session import Base, SessionLocal, engine
from app.main import app
from app.routers import chat


@pytest.fixture(scope="module", autouse=True)
def database():
    Base.metadata.create_all(bind=engine)
    with SessionLocal() as db:
        seed_database(db)
    yield
    engine.dispose()


@pytest.fixture(autouse=True)
def quick_stream(monkeypatch):
    monkeypatch.setattr(chat, "ORDER_POLL_SECONDS", 0.01)
    monkeypatch.setattr(chat, "ORDER_STREAM_SECONDS", 0.2)


client = TestClient(app)


def _user_with_order(place: bool = True):
    body = {"diet": "nonveg", "allergens": [], "city": "Bengaluru", "budget": 3000}
    token = client.post("/api/eval/token", json=body).json()["token"]
    headers = {"Authorization": f"Bearer {token}"}
    order_id = None
    if place:
        client.post("/api/v1/cart/items", headers=headers, json={"dish_id": "D0001", "quantity": 1}).raise_for_status()
        conf = client.post("/api/v1/orders/prepare", headers=headers, json={}).json()["confirmation_token"]
        approval = client.post("/api/v1/orders/approve", headers=headers, json={"confirmation_token": conf}).json()
        order = client.post(
            "/api/v1/orders/confirm",
            headers=headers,
            json={"confirmation_token": conf, "approval_token": approval["approval_token"]},
        )
        order_id = order.json()["id"]
    with SessionLocal() as db:
        user_id = resolve_user_from_token(token, db).id
    return headers, user_id, order_id


def _events(text: str) -> list[dict]:
    return [json.loads(line[6:]) for line in text.splitlines() if line.startswith("data: ")]


def _age(order_id: str, seconds: int) -> None:
    with SessionLocal() as db:
        order = db.query(Order).filter(Order.id == order_id).one()
        order.created_at = datetime.now(timezone.utc) - timedelta(seconds=seconds)
        db.commit()


def test_current_status_is_sent_once_and_only_to_its_owner():
    mine, _, order_id = _user_with_order()
    other, _, _ = _user_with_order(place=False)

    response = client.get("/api/v1/chat/order-updates", headers=mine)

    assert response.headers["content-type"].startswith("text/event-stream")
    assert [(e["order_id"], e["status"]) for e in _events(response.text)] == [(order_id, "PLACED")]
    assert _events(client.get("/api/v1/chat/order-updates", headers=other).text) == []


def test_login_is_required():
    assert client.get("/api/v1/chat/order-updates").status_code == 401


def test_each_status_change_is_pushed_on_the_same_stream():
    _, user_id, order_id = _user_with_order()

    async def collect() -> list[str]:
        statuses, ages = [], [20, 600]
        async for chunk in chat.order_update_events(user_id):
            if events := _events(chunk):
                statuses.append(events[0]["status"])
                if ages:
                    _age(order_id, ages.pop(0))  # time passes
        return statuses

    assert asyncio.run(collect()) == ["PLACED", "ACCEPTED", "DELIVERED"]


def test_an_old_finished_order_is_not_repeated():
    headers, _, order_id = _user_with_order()
    _age(order_id, 3600)
    client.get(f"/api/v1/orders/{order_id}", headers=headers).raise_for_status()  # now delivered
    with SessionLocal() as db:
        db.query(Order).filter(Order.id == order_id).update({"updated_at": datetime.now(timezone.utc) - timedelta(hours=1)})
        db.commit()

    assert _events(client.get("/api/v1/chat/order-updates", headers=headers).text) == []
