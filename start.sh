#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

echo "========================================================"
echo "  Twiggy Genie - Portable One-Click Launcher (macOS/Linux)"
echo "========================================================"

# 1. Check Python & Node
if command -v python3 >/dev/null 2>&1; then
  PY_CMD="python3"
elif command -v python >/dev/null 2>&1; then
  PY_CMD="python"
else
  echo "[ERROR] Python 3.10+ not found. Please install it first."
  exit 1
fi

if ! command -v npm >/dev/null 2>&1; then
  echo "[ERROR] Node.js / npm not found. Please install LTS from https://nodejs.org/"
  exit 1
fi

# 2. Ensure backend .env exists
if [ ! -f "$ROOT/backend/.env" ]; then
  cp "$ROOT/backend/.env.example" "$ROOT/backend/.env"
  echo "[INFO] Created backend/.env from .env.example"
  echo "       (Optional: add GEMINI_API_KEY in backend/.env for live Gemini chat)"
fi

# 3. Create venv & install backend deps if missing
if [ ! -f "$ROOT/backend/.venv/bin/python" ]; then
  echo "[INFO] Creating Python virtual environment..."
  "$PY_CMD" -m venv "$ROOT/backend/.venv"
  echo "[INFO] Installing backend dependencies..."
  "$ROOT/backend/.venv/bin/python" -m pip install -r "$ROOT/backend/requirements.txt"
fi

# 4. Install frontend deps if missing
if [ ! -d "$ROOT/frontend/node_modules" ]; then
  echo "[INFO] Installing frontend dependencies..."
  (cd "$ROOT/frontend" && npm install)
fi

cleanup() {
  echo ""
  echo "[INFO] Shutting down Twiggy Genie..."
  kill "${BACK_PID:-}" "${FRONT_PID:-}" 2>/dev/null || true
}
trap cleanup EXIT INT TERM

# 5. Start backend & frontend
(cd "$ROOT/backend" && .venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload) &
BACK_PID=$!

sleep 2

(cd "$ROOT/frontend" && npm run dev) &
FRONT_PID=$!

echo ""
echo "[READY] Web App:  http://localhost:5173"
echo "        API Docs: http://127.0.0.1:8000/docs"
echo "        MCP URL:  http://127.0.0.1:8000/mcp"
echo "        Demo:     press 'Try the demo' on the login page"
echo "Press Ctrl+C to stop both servers."

wait
