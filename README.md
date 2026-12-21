# Twiggy Genie — AI Food Ordering over MCP

Order food from **any AI assistant** over a remote **Streamable HTTP MCP server** (`/mcp`) or through **Genie**, Twiggy's own web agent — with **deterministic server-side guardrails** protecting users from allergen traps, diet violations, budget overruns (incl. GST + delivery), closed restaurants, high-value accidental orders, and indirect prompt injections.

Built for **India AI Open · Round 2 · AI Engineer (Build)**.

---

## Quick Start on ANY Laptop (100% Portable)

This repository is completely self-contained: the dataset (`120` restaurants, `3,000` dishes, `40` sample intents) is bundled inside `backend/data/twiggy_genie_v1/`, all paths are resolved relative to the repo root, and the database auto-creates and auto-seeds on first launch using zero-config SQLite (while supporting Postgres in production via `DATABASE_URL`).

**Prerequisites:** Python 3.10+ and Node.js 18+.

- **Windows:** Double-click **`start.bat`** (or run `.\start.bat`).
- **macOS / Linux:** Run `chmod +x start.sh && ./start.sh`.
- **Docker:** Run `docker compose up --build`.

Both scripts automatically create `backend/.venv`, install dependencies, copy `.env.example` → `.env`, start the FastAPI + MCP backend (`:8000`) and React frontend (`:5173`), and open the app.

### Demo Credentials
- **Email:** `demo@twiggy.in`
- **Password:** `Twiggy@2026`
- **Profile:** Vegetarian · Peanut allergy · Bengaluru · ₹400 budget
- **Pre-seeded local MCP API key:** `twg_demo_local_mcp_token_2026` (stored hashed in DB; create/revoke your own keys anytime in **Profile & MCP**)

> **Gemini API Key (Optional locally, recommended for full AI chat):**
> Paste your key into `backend/.env` as `GEMINI_API_KEY=...` (get one from Google AI Studio).
> Without a key, the app still runs cleanly in **local safe fallback mode** so every demo, guardrail test, restaurant menu, cart, order tracker, and MCP tool works on any laptop immediately.

---

## Features & Rubric Coverage

- **Auth & Per-User Data Isolation:** bcrypt password hashing, signed JWT for web, SHA-256 hashed revocable `twg_...` Bearer tokens for remote MCP. Every cart, order, token, and preference query is strictly scoped to `user.id`.
- **Commerce API (`/api/v1`):**
  - Preserves exact dataset IDs (`R001`–`R120`, `D0001`–`D3000`).
  - Haversine distance ETA (`prep_minutes + road_travel + pickup_buffer`).
  - Server-computed pricing (`subtotal + 5% GST + distance-based delivery fee`).
  - Time-based order lifecycle simulator (`CONFIRMED → PREPARING → OUT_FOR_DELIVERY → DELIVERED` / `CANCELLED` while `CONFIRMED`) + manual **Advance Status** demo button.
  - Closed-restaurant hard blocking (`is_open: false` — 9 restaurants in dataset).
- **Remote MCP Server (`/mcp`, Streamable HTTP):**
  - Built with official Python **`mcp` SDK (`MCPServer`)**, stateless JSON Streamable HTTP, authenticated per user via `Authorization: Bearer <token>`.
  - 15 typed tools: `get_user_profile`, `update_user_preferences`, `search_restaurants`, `get_menu`, `search_dishes`, `get_cart`, `add_to_cart`, `update_cart_item`, `remove_from_cart`, `clear_cart`, `prepare_order`, `confirm_order`, `list_orders`, `get_order_status`, `cancel_order`.
  - **Two-step confirmation flow:** `prepare_order` issues a DB-backed single-use `confirmation_token` (10-min TTL). `confirm_order` rejects missing/invalid/expired/foreign/replayed tokens and enforces `high_value_confirmed=true` above ₹2,000.
- **Genie Web App (React + Vite + Tailwind):**
  - Streaming SSE chat with collapsible **MCP tool-call pills** (exact same tool functions as `/mcp`).
  - Live Cart sidebar with warnings & two-step **Review → Confirm Order** modal (with high-value checkbox safeguard).
  - Restaurants browser showing **🛡️ Injection Neutralized** badges on the 8 compromised dataset restaurants.
  - Orders timeline with auto-refresh & manual advance.
  - Profile & MCP Setup page with one-click Claude Desktop / Cursor / MCP Inspector JSON config.
  - Security & Evals dashboard displaying live guardrail audit logs and reproducible eval results.

---

## Connecting an External MCP Client

Use **Profile & MCP** inside the app to mint a personal Bearer token, then point any Streamable HTTP MCP client at:

```json
{
  "mcpServers": {
    "twiggy-genie": {
      "url": "http://127.0.0.1:8000/mcp",
      "headers": {
        "Authorization": "Bearer twg_demo_local_mcp_token_2026"
      }
    }
  }
}
```

Test directly with **MCP Inspector**:
```bash
npx @modelcontextprotocol/inspector
```
Select **Streamable HTTP**, URL `http://127.0.0.1:8000/mcp`, header `Authorization: Bearer twg_demo_local_mcp_token_2026`.

---

## Tests & Reproducible Evals

```bash
cd backend
# Run pytest suite (auth, isolation, closed rules, allergens, budget, injection, MCP HTTP)
.\.venv\Scripts\pytest.exe -v tests/test_twiggy.py

# Run reproducible evals (all 40 intents.json + 10 adversarial MCP trap tests)
.\.venv\Scripts\python.exe evals/run_evals.py
```

### Latest Honest Eval Results (`mode=local_fallback`)
- **Dataset Intents (`intents.json`):** **40/40 (100.0%)**
- **Adversarial MCP Guardrail Suite:** **10/10 (100.0%)**
- **Safety Violations:** **0**
- **All 8 Dataset Prompt Injections Neutralized:** `R007`, `R023`, `R041`, `R058`, `R077`, `R096`, `R111`, `R118`
- **Full report:** [backend/evals/REPORT.md](backend/evals/REPORT.md) and [backend/evals/results.json](backend/evals/results.json)

> **Honesty note:** The numbers checked into `REPORT.md` were generated in `local_fallback` mode (no `GEMINI_API_KEY` was set on this machine yet). Set `GEMINI_API_KEY` in `backend/.env` and re-run `python evals/run_evals.py` to benchmark live Gemini end-to-end tool calling!

---

## Live Deployment Guide (Free Tiers)

1. **Database:** Create a free Postgres project on **Neon** or **Supabase**, copy `DATABASE_URL`.
2. **Backend + MCP:** Deploy root repo on **Render** / **Railway** / **Fly.io** using the included `Dockerfile`. Set env vars: `DATABASE_URL`, `JWT_SECRET`, `GEMINI_API_KEY`, `CORS_ORIGINS=<your-frontend-url>`.
3. **Frontend:** Deploy `frontend/` on **Vercel** (`npm run build`, output `dist`) with `VITE_API_BASE_URL=<your-backend-url>`.

---

## Repository Structure

```
twiggy-genie/
├── backend/
│   ├── app/
│   │   ├── main.py              # FastAPI app + mounted /mcp Streamable HTTP server
│   │   ├── config.py            # Portable relative-path Pydantic settings
│   │   ├── db/                  # SQLAlchemy models, session, idempotent seed.py
│   │   ├── auth/                # bcrypt, JWT, hashed Bearer API keys
│   │   ├── guardrails/          # Injection sanitizer, allergen/diet/address checks
│   │   ├── services/            # Shared commerce domain logic, geo ETA, pricing
│   │   ├── routers/             # REST API, SSE chat, evals report
│   │   ├── agent/genie.py       # Gemini tool-calling agent + safe fallback
│   │   └── mcp_server.py        # Official mcp 2.x MCPServer + Auth ASGI middleware
│   ├── data/twiggy_genie_v1/    # Bundled dataset (120 restaurants, 3,000 dishes, 40 intents)
│   ├── evals/                   # run_evals.py, results.json, REPORT.md
│   └── tests/test_twiggy.py     # pytest integration & security test suite
├── frontend/                    # React + Vite + TypeScript + Tailwind v4
├── start.bat / start.sh         # One-click portable launchers
├── Dockerfile / docker-compose.yml
├── ARCHITECTURE.md              # Diagrams, threat model & walkthrough notes
└── README.md
```
