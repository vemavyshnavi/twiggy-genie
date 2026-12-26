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

### Local Development
Development mode keeps local demo-user seeding enabled; override `DEMO_USER_EMAIL` and `DEMO_USER_PASSWORD` in your local environment if needed. Create MCP API tokens from **Profile & MCP**. Demo-user and demo-token provisioning is disabled when `APP_ENV=production`.

For public deployments, set `APP_ENV=production` and provide a newly generated `JWT_SECRET` through the hosting provider's secret manager. Generate one with Python's cryptographic `secrets` module:

```bash
python -c "import secrets; print(secrets.token_urlsafe(32))"
```

This produces a 32-byte random value encoded as a URL-safe string. Production validation also rejects known defaults, repeated characters, obvious sequences, and low-diversity values. These checks are heuristics: a string's length or appearance cannot prove how it was generated, so use the command above and never reuse or commit the value.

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
  - Time-based order lifecycle simulator (`PLACED → ACCEPTED → PREPARING → OUT_FOR_DELIVERY → DELIVERED`); orders can be cancelled only while `PLACED`. Includes the manual **Advance Status** demo button.
  - Closed-restaurant hard blocking (`is_open: false` — 9 restaurants in dataset).
- **Remote MCP Server (`/mcp`, Streamable HTTP):**
  - Built with official Python **`mcp` SDK (`MCPServer`)**, stateless JSON Streamable HTTP, authenticated per user via `Authorization: Bearer <token>`.
  - Typed tools include `get_user_profile`, `update_user_preferences`, `search_restaurants`, `get_menu`, `search_dishes`, `get_cart`, `add_to_cart`, `update_cart_item`, `remove_from_cart`, `clear_cart`, `prepare_order`, `approve_order`, `confirm_order`, `list_orders`, `get_order_status`, and `cancel_order`, plus the required compatibility aliases.
  - **Explicit approval checkout:** `prepare_order` issues a DB-backed single-use `confirmation_token` (10-min TTL). After the user approves the displayed summary, `approve_order` issues a user- and snapshot-bound, single-use approval token; `confirm_order` rechecks current diet/allergens, cart, pricing, budget, and approval expiry before placement.
- **Genie Web App (React + Vite + Tailwind):**
  - Streaming SSE chat with collapsible **MCP tool-call pills** (exact same tool functions as `/mcp`).
  - Live Cart sidebar with warnings & explicit **Review → Approve & Place Order** modal (with high-value checkbox safeguard).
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
        "Authorization": "Bearer YOUR_PERSONAL_MCP_API_TOKEN"
      }
    }
  }
}
```

Test directly with **MCP Inspector**:
```bash
npx @modelcontextprotocol/inspector
```
Select **Streamable HTTP**, URL `http://127.0.0.1:8000/mcp`, and provide your personal MCP API token as a Bearer header.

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
2. **Backend + MCP:** Deploy root repo on **Render** / **Railway** / **Fly.io** using the included `Dockerfile`. Set `APP_ENV=production`, a newly generated `JWT_SECRET` (see the command above), `DATABASE_URL`, `GEMINI_API_KEY`, and `CORS_ORIGINS=<your-frontend-url>` in the host's environment/secret manager.
3. **Frontend:** Deploy `frontend/` on **Vercel** (`npm run build`, output `dist`) with `VITE_API_BASE_URL=<your-backend-url>`.

### Reusing a Development Database

Production seeding does not create demo users or deterministic demo MCP tokens, but it also does not revoke credentials already stored in a reused database. Prefer a new, empty production database. If reuse is unavoidable:

1. Back up the database and perform the review on a protected copy before connecting it to a public deployment.
2. Identify the seeded account using the configured `DEMO_USER_EMAIL`. Its seeded MCP token is stored as a hash, associated with that account, and named `Demo MCP Key (Pre-seeded)`; revoke that token by setting its `is_active` field to false after reviewing the exact matching row. The authenticated **Profile & MCP** token-management screen can also revoke it.
3. Do not delete the demo user without reviewing its data. User deletion cascades to its cart, API tokens, and orders. The application has no account-disable/password-reset endpoint; if retaining its history, use a reviewed one-time maintenance operation to replace its password hash with a hash produced by the existing password hasher for a newly generated, discarded random password. Otherwise, delete only after confirming the account's related data is explicitly disposable and backed up.
4. Verify the token is inactive and that no other seeded credentials remain before enabling public access. Application startup does not perform this cleanup.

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
