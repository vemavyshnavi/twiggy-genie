"""Point every test run at a throwaway database before any app module is imported."""

import os
import socket
import subprocess
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path

import httpx
import pytest

BACKEND_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND_DIR))

os.environ["DATABASE_URL"] = f"sqlite:///{(Path(tempfile.mkdtemp()) / 'pytest.db').as_posix()}"
os.environ["GEMINI_API_KEY"] = ""
os.environ["ENFORCE_OPENING_HOURS"] = "false"  # the default, whatever backend/.env says

from app.services import hours

# 8 PM in India: both the 10:00-23:00 and the 18:00-02:00 restaurants are open.
EVENING = datetime(2026, 12, 26, 20, 0, tzinfo=hours.INDIA_TIME)


@pytest.fixture(autouse=True)
def evening_in_india(monkeypatch):
    """Tests must not depend on the time of day they run at."""
    monkeypatch.setattr(hours, "india_now", lambda: EVENING)


@pytest.fixture
def live_server(tmp_path):
    """The whole app in its own process, for tests that use a real MCP client over HTTP.

    It has its own database. Stopping it while this process opened the same SQLite file gave "disk I/O error".
    """
    with socket.create_server(("127.0.0.1", 0)) as sock:
        port = sock.getsockname()[1]
    start = (
        "import uvicorn; from datetime import datetime; from app.services import hours; "
        f"now = datetime.fromisoformat({EVENING.isoformat()!r}); hours.india_now = lambda: now; "
        f"uvicorn.run('app.main:app', host='127.0.0.1', port={port}, log_level='error')"
    )
    with tempfile.TemporaryFile() as log:
        process = subprocess.Popen(
            [sys.executable, "-c", start], cwd=BACKEND_DIR, stdout=subprocess.DEVNULL, stderr=log,
            env={**os.environ, "DATABASE_URL": f"sqlite:///{(tmp_path / 'server.db').as_posix()}"},
        )
        base_url = f"http://127.0.0.1:{port}"
        try:
            deadline = time.monotonic() + 30
            while True:
                try:
                    if httpx.get(f"{base_url}/health", timeout=1).status_code == 200:
                        break
                except httpx.TransportError:
                    pass
                if process.poll() is not None or time.monotonic() > deadline:
                    log.seek(0)
                    pytest.fail(f"The server did not start:\n{log.read().decode(errors='replace')}")
                time.sleep(0.1)
            yield base_url
        finally:
            process.terminate()
            process.wait(timeout=10)
