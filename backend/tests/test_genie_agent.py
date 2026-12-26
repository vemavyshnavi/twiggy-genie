"""Genie chat behaviour when Gemini is slow or fails."""

import json
import socket
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import httpx
import pytest
import uvicorn
from google.genai import types

from app.agent import genie
from app.config import settings
from app.db.seed import seed_database
from app.db.session import Base, SessionLocal, engine
from app.main import app


@pytest.fixture(scope="module", autouse=True)
def database():
    Base.metadata.create_all(bind=engine)
    with SessionLocal() as db:
        seed_database(db)
    yield
    engine.dispose()


@pytest.fixture
def silent_gemini(monkeypatch):
    """Point the real Gemini SDK at a local server that accepts requests and never answers."""
    listener = socket.create_server(("127.0.0.1", 0))
    connections: list[socket.socket] = []

    def accept():
        while True:
            try:
                connections.append(listener.accept()[0])
            except OSError:
                return

    threading.Thread(target=accept, daemon=True).start()
    monkeypatch.setattr(settings, "gemini_api_key", "test-key")
    monkeypatch.setenv("GOOGLE_GEMINI_BASE_URL", f"http://127.0.0.1:{listener.getsockname()[1]}")
    yield connections
    listener.close()
    for conn in connections:
        conn.close()


@pytest.fixture
def base_url():
    """Run the app in a real server, so a blocked event loop shows up as a request timeout."""
    sock = socket.create_server(("127.0.0.1", 0))
    server = uvicorn.Server(uvicorn.Config(app, lifespan="off", log_level="error"))
    thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{sock.getsockname()[1]}"
    server.should_exit = True
    server.force_exit = True
    thread.join(timeout=10)


def _new_user_headers(base_url: str) -> dict:
    body = {"diet": "veg", "allergens": ["peanuts"], "city": "Bengaluru", "budget": 1000}
    token = httpx.post(f"{base_url}/api/eval/token", json=body, timeout=10).json()["token"]
    return {"Authorization": f"Bearer {token}"}


def _chat(base_url: str, headers: dict, message: str) -> list[dict]:
    response = httpx.post(f"{base_url}/api/v1/chat/stream", headers=headers, json={"message": message}, timeout=20)
    return [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")]


def test_server_still_answers_while_many_chats_wait_for_gemini(silent_gemini, base_url, monkeypatch):
    monkeypatch.setattr(genie, "GEMINI_TIMEOUT_SECONDS", 6.0)
    waiting = 20  # more than the 15 connections in SQLAlchemy's default pool
    users = [_new_user_headers(base_url) for _ in range(waiting)]

    with ThreadPoolExecutor(waiting) as pool:
        chats = [pool.submit(_chat, base_url, headers, "hello") for headers in users]
        deadline = time.monotonic() + 5
        while len(silent_gemini) < waiting and time.monotonic() < deadline:
            time.sleep(0.02)
        assert len(silent_gemini) >= waiting

        assert httpx.get(f"{base_url}/health", timeout=2).status_code == 200
        assert httpx.get(f"{base_url}/api/v1/cart", headers=users[0], timeout=2).status_code == 200
        assert not any(chat.done() for chat in chats)

        for chat in chats:
            assert chat.result()[-1]["type"] == "done"


def test_gemini_timeout_uses_the_fallback_when_nothing_changed(silent_gemini, base_url, monkeypatch):
    assert genie.GEMINI_TIMEOUT_SECONDS == 30
    monkeypatch.setattr(genie, "GEMINI_TIMEOUT_SECONDS", 0.3)

    events = _chat(base_url, _new_user_headers(base_url), "hello")

    message = next(e for e in events if e["type"] == "message")
    assert message["mode"] == "fallback" and genie.BUSY_NOTICE in message["content"]
    assert "Preferred cuisine" in message["content"]


def test_gemini_failure_after_a_cart_change_does_not_touch_the_cart_again(base_url, monkeypatch):
    """The fallback would obey "clear cart" and wipe the dish Gemini had just added."""

    def call(name, **args):
        part = types.Part(function_call=types.FunctionCall(name=name, args=args))
        content = types.Content(role="model", parts=[part])
        return types.GenerateContentResponse(candidates=[types.Candidate(content=content)])

    script = [call("clear_cart"), call("add_to_cart", dish_id="D0001", quantity=1), RuntimeError("Gemini went away")]

    async def generate_content(**_):
        step = script.pop(0)
        if isinstance(step, Exception):
            raise step
        return step

    async def aclose():
        pass

    fake = SimpleNamespace(aio=SimpleNamespace(models=SimpleNamespace(generate_content=generate_content), aclose=aclose))
    monkeypatch.setattr(settings, "gemini_api_key", "test-key")
    monkeypatch.setattr(genie.genai, "Client", lambda **_: fake)
    headers = _new_user_headers(base_url)

    events = _chat(base_url, headers, "clear cart and add one D0001")

    assert script == []
    assert [e["tool"] for e in events if e["type"] == "tool_call"] == ["clear_cart", "add_to_cart"]
    cart = httpx.get(f"{base_url}/api/v1/cart", headers=headers, timeout=5).json()
    assert [(i["dish_id"], i["quantity"]) for i in cart["items"]] == [("D0001", 1)]
    message = next(e for e in events if e["type"] == "message")
    assert message["mode"] == "fallback"
    assert "already done: cleared your cart, added to your cart" in message["content"]
    history = httpx.get(f"{base_url}/api/v1/chat/history", headers=headers, timeout=5).json()["messages"]
    assert [t["tool"] for t in history[-1]["tool_calls"]] == ["clear_cart", "add_to_cart"]
