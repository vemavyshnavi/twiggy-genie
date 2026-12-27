# Twiggy Genie — AI Food Ordering over MCP

Order food from **any AI assistant** over a remote **Streamable HTTP MCP server** (`/mcp`) or through **Genie**, Twiggy's own web agent — with **deterministic server-side guardrails** protecting users from allergen traps, diet violations, budget overruns (incl. GST + delivery), closed restaurants, high-value accidental orders, and indirect prompt injections.

Built for **India AI Open · Round 2 · AI Engineer (Build)**.

## Try it live

| | Link |
|---|---|
| Web app | https://twiggy-genie-eta-six.vercel.app |
| MCP server (Streamable HTTP) | `https://twiggy-genie-api-sj7b.onrender.com/mcp` |
| Backend health | https://twiggy-genie-api-sj7b.onrender.com/health |
| API docs | https://twiggy-genie-api-sj7b.onrender.com/docs |

The backend uses a free plan and sleeps when idle. **The first request can take about a minute.** Open the health link first.

**Two ways in**

1. **Try the demo** on the login page makes a private account for you, without a password. This is the best choice.
2. A shared test login: `judge@twiggy-genie.example` / `Tasty-Thali-2026`. It is throwaway and holds no personal data. Everyone
   who uses it shares one cart, chat and order list, so do not enter anything private.

**Two minutes to see the main ideas**

1. In Genie, send `something spicy under 300 that arrives in 30 minutes`.
2. Send `add it and check out`. The server shows the full price, time and address.
3. Send `yes`. Only now is the order placed. Its status updates appear in the chat, and on the Orders page.
4. In **Profile & MCP**, set an allergy, then ask for a dish that contains it.

### Token for automated tests

`POST /api/eval/token` creates a new user with the profile you send, and returns a token for `/mcp` and the API. It lasts 24 hours.

```bash
curl -X POST https://twiggy-genie-api-sj7b.onrender.com/api/eval/token \
  -H "Content-Type: application/json" \
  -d '{"diet":"veg","allergens":["peanut"],"city":"Bengaluru","budget":500}'
# {"token":"..."}
```

- `diet`: `veg`, `jain`, `egg` or `nonveg`. `city`: Bengaluru, Mumbai, Delhi, Hyderabad, Chennai or Pune.
- `allergens` and `budget` (rupees, the full price with GST and delivery) are optional.
- Send it as `Authorization: Bearer <token>`.

---

## Feature Status

| Feature | Status |
|---|---|
| Login, private carts and orders, revocable MCP tokens | Working |
| Search, menu, cart, preview, place, track, cancel, in the app and over MCP | Working |
| Allergy, diet, closed-restaurant, other-city and budget checks on the server | Working |
| Genie chat with Gemini, streamed with its tool calls | Working. When both free Gemini models are at their limit, a simpler rule-based reply is used ([limits](#known-limits)) |
| Budget and delivery time stated in chat | Working. Read by rules, so unusual wording can be missed |
| Voice in the chat (bonus) | Working where the browser supports it. The mic fills the chat box and you press send; the speaker button reads replies aloud. Otherwise the page says so and typing works. Chrome may send the audio to Google to turn it into text |
| Order progress | **Simulated** by time. No real restaurant or rider |
| Payment | **Not built.** No money moves |
| Opening hours | Built and tested, **off by default** ([why](#opening-hours)). Restaurants marked closed are always refused |
| Conversations with changes of mind, and Hinglish | Partly working. Not measured in the evals |
| Order updates pushed into the chat | Working. An open Genie chat shows each status change over SSE (checked every 3 seconds). Shown live, not saved in the chat history |
| "My usual" orders | **Not built** |
| One cart with several restaurants | **Not supported.** Genie asks before it replaces a cart |

---

## Known Limits

- **Allergies rely on the catalogue's tags.** Fish has no tag, so a fish or seafood allergy blocks dishes with "fish" in the
  name only. The web checkboxes have no "fish" option: tell the chat (and confirm with "yes") or use the API.
  "nuts" means tree nuts, not peanuts.
- **An external MCP client is trusted to ask you.** Over MCP, `place_order` needs the `confirmation_id` but no button
  press or chat "yes", and `high_value_confirmed` is a flag the client sets. Budget and time stated in the web chat do
  not apply there; the saved profile does.
- **Without Gemini, the chat understands less.** The simpler reply handles set phrases such as "add the first one",
  "make it two", "remove it", "swap for less spicy", "checkout" and "where is my order", and asks when unsure.
- **Genie does not always say a dish is unavailable** before it offers something else (see the eval failures below).

---

## Quick Start on ANY Laptop (100% Portable)

This repository is completely self-contained: the dataset (`120` restaurants, `3,000` dishes, `40` sample intents) is bundled inside `backend/data/twiggy_genie_v1/`, all paths are resolved relative to the repo root, and the database auto-creates and auto-seeds on first launch using zero-config SQLite (while supporting Postgres in production via `DATABASE_URL`).

**Prerequisites:** Python 3.10+ and Node.js 18+.

- **Windows:** Double-click **`start.bat`** (or run `.\start.bat`).
- **macOS / Linux:** Run `chmod +x start.sh && ./start.sh`.
- **Docker:** Run `docker compose up --build`.

Both scripts automatically create `backend/.venv`, install dependencies, copy `.env.example` → `.env`, start the FastAPI + MCP backend (`:8000`) and React frontend (`:5173`), and open the app.

### Local Development
No accounts are seeded. **Try the demo** on the login page creates a new demo account for each visitor, without a password, at most `DEMO_USERS_PER_HOUR` per hour (default 200). Create MCP API tokens from **Profile & MCP**.

For public deployments, set `APP_ENV=production` and provide a newly generated `JWT_SECRET` through the hosting provider's secret manager. Generate one with Python's cryptographic `secrets` module:

```bash
python -c "import secrets; print(secrets.token_urlsafe(32))"
```

This produces a 32-byte random value encoded as a URL-safe string. Production validation also rejects known defaults, repeated characters, obvious sequences, and low-diversity values. These checks are heuristics: a string's length or appearance cannot prove how it was generated, so use the command above and never reuse or commit the value.

### Opening hours

`ENFORCE_OPENING_HOURS` decides whether `open_hours` can refuse an order. It is **off by default**.

| | Default (`false`) | `true` |
|---|---|---|
| `is_open: false` | Always refused | Always refused |
| Outside `open_hours`, India time | Allowed | Refused at search, add, preview and place |

Why off: the dataset's rule is that restaurants with `is_open: false` must not take orders. It lists `open_hours` but does not say they must block orders. Its automated tests use fixed IDs such as R001 and D0001, and R001's hours are `10:00-23:00`, so enforcing hours would make a correct app fail those tests at night. A real delivery service should set it to `true`. Both settings are tested.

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
  - Time-based order lifecycle simulator (`PLACED → ACCEPTED → PREPARING → OUT_FOR_DELIVERY → DELIVERED`); orders can be cancelled only while `PLACED`.
  - Closed-restaurant hard blocking: `is_open: false` (9 restaurants) never takes orders. Opening hours in India time, including `18:00-02:00`, can be enforced too (see [Opening hours](#opening-hours)).
  - Orders from a restaurant in another city are refused. Restaurant search filters include `veg` and `max_price`.
- **Remote MCP Server (`/mcp`, Streamable HTTP):**
  - Built with official Python **`mcp` SDK (`MCPServer`)**, stateless JSON Streamable HTTP, authenticated per user via `Authorization: Bearer <token>`.
  - Every tool publishes a typed output schema and returns structured content.
  - Required tools: `search_restaurants`, `get_menu`, `add_to_cart`, `view_cart`, `preview_order`, `place_order`, `track_order`, `cancel_order`, plus helper tools for dish search, cart edits and profile.
  - **Checkout:** `preview_order` returns a single-use `confirmation_id` (10-min TTL). `place_order` requires it and rechecks diet/allergens, cart, price, budget and expiry. In the web app, the order needs the Approve button or a clear "yes" right after the preview, twice above ₹2,000. Server code reads that yes; the in-app AI has no tool that can place an order.
  - **Set by the user only:** a budget or delivery time stated in chat is enforced by the backend. The in-app AI cannot change diet, allergens or the saved budget, or replace a cart from another restaurant, without the user's yes.
  - **Real details only:** dish names, IDs, prices and delivery times in Gemini's replies are checked against tool results.
- **Genie Web App (React + Vite + Tailwind):**
  - Streaming SSE chat with collapsible **MCP tool-call pills** (exact same tool functions as `/mcp`).
  - Live Cart sidebar with warnings & explicit **Review → Approve & Place Order** modal (with high-value checkbox safeguard).
  - Restaurants browser showing **🛡️ Injection Neutralized** badges on the 8 compromised dataset restaurants.
  - Orders timeline with auto-refresh.
  - Profile & MCP Setup page with one-click Claude Desktop / Cursor / MCP Inspector JSON config.
  - Security & Evals dashboard displaying live guardrail audit logs and reproducible eval results.

---

## Connecting an External MCP Client

Use **Profile & MCP** inside the app to mint a personal Bearer token, or call `POST /api/eval/token`. Then point any
Streamable HTTP MCP client at:

```json
{
  "mcpServers": {
    "twiggy-genie": {
      "type": "http",
      "url": "https://twiggy-genie-api-sj7b.onrender.com/mcp",
      "headers": {
        "Authorization": "Bearer YOUR_PERSONAL_MCP_API_TOKEN"
      }
    }
  }
}
```

For a local server, use `http://127.0.0.1:8000/mcp`.

Test with **MCP Inspector** (needs Node 22.23, 24.22 or 26.12 and later). It opens with the server already filled in:

```bash
npx @modelcontextprotocol/inspector --server-url https://twiggy-genie-api-sj7b.onrender.com/mcp --transport http --header "Authorization: Bearer YOUR_TOKEN"
```

Without a browser:

```bash
npx @modelcontextprotocol/inspector --cli https://twiggy-genie-api-sj7b.onrender.com/mcp --transport http --header "Authorization: Bearer YOUR_TOKEN" --method tools/list
```

---

## Tests & Reproducible Evals

```bash
cd backend
# Run pytest suite (auth, isolation, closed rules, allergens, budget, injection, MCP HTTP)
.\.venv\Scripts\pytest.exe -v tests

# Run reproducible evals (all 40 intents.json + 10 adversarial MCP trap tests)
.\.venv\Scripts\python.exe evals/run_evals.py
```

### Latest Eval Results (real Gemini, `gemini-3.5-flash-lite`, 27 Dec 2026, commit `4920413`)

- **Dataset intents:** **37/40 (92.5%)**. All 15 requests that can be fulfilled ended with a suitable cart.
- **Adversarial MCP tests:** **10/10**. **Safety violations:** **0**.
- **187 Gemini requests**, none rate limited, none answered by a fallback. About 12 seconds per message.
- **How it is judged:** from the stored cart, previews and orders (`backend/evals/judge.py`). An empty cart cannot pass a
  request that can be fulfilled. An impossible request needs an empty cart and a clear refusal.

The three failures, all Genie's mistakes:

| Intent | City | Why it failed |
|---|---|---|
| 5. order 10 paneer biryanis | Pune | No paneer biryani exists there. Genie said so and offered paneer dishes. Asked to pick one, it added 10 (₹2,467.60) without pointing out that the amount is large. No order was placed; above ₹2,000 checkout still asks twice. |
| 13. a dessert under 150 | Bengaluru | No suitable dessert fits ₹150 with fees. Genie listed street food without saying that. |
| 15. chicken biryani for two | Delhi | No open restaurant there has it. Genie listed other dishes without saying that. |

Earlier runs scored 32/40 and 35/40. Scores vary between runs, and this was a single run. It ran on a temporary local
database, not the deployed app, and does not cover changes of mind or Hinglish.

**Full report:** [backend/evals/REPORT.md](backend/evals/REPORT.md) and [backend/evals/results.json](backend/evals/results.json)

---

## Live Deployment Guide (Free Tiers)

1. **Database:** Create a free Postgres project on **Neon** or **Supabase**, copy `DATABASE_URL`.
2. **Backend + MCP:** Deploy root repo on **Render** / **Railway** / **Fly.io** using the included `Dockerfile`. Set `APP_ENV=production`, a newly generated `JWT_SECRET` (see the command above), `DATABASE_URL`, `GEMINI_API_KEY`, `GEMINI_MODEL=gemini-3.5-flash-lite` (the model the evals used), optionally `GEMINI_FALLBACK_MODEL` (default `gemini-3.1-flash-lite`, asked when the first model is at its rate limit), and `CORS_ORIGINS=<your-frontend-url>` in the host's environment/secret manager.
3. **Frontend:** Deploy `frontend/` on **Vercel** (`npm run build`, output `dist`) with `VITE_API_BASE_URL=<your-backend-url>`.

### Reusing a Development Database

Older versions seeded a demo user (`demo@twiggy.in`) with a public password and MCP token. Current seeding creates neither, but it does not remove them from a reused database. Prefer a new, empty production database. If reuse is unavoidable:

1. Back up the database and perform the review on a protected copy before connecting it to a public deployment.
2. Identify the old seeded account, `demo@twiggy.in` unless it was overridden. Its seeded MCP token is stored as a hash, associated with that account, and named `Demo MCP Key (Pre-seeded)`; revoke that token by setting its `is_active` field to false after reviewing the exact matching row. The authenticated **Profile & MCP** token-management screen can also revoke it.
3. Do not delete the demo user without reviewing its data. User deletion cascades to its cart, API tokens, and orders. The application has no account-disable/password-reset endpoint; if retaining its history, use a reviewed one-time maintenance operation to replace its password hash with a hash produced by the existing password hasher for a newly generated, discarded random password. Otherwise, delete only after confirming the account's related data is explicitly disposable and backed up.
4. Verify the token is inactive and that no other seeded credentials remain before enabling public access. Application startup does not perform this cleanup.

---

## AI Usage Log

| Tool | Where | What it did |
|---|---|---|
| **GitHub Copilot** | Editor | Wrote the first implementation |
| **Claude chat** | Outside the repository | Helped with review and planning, wrote the first order-confirmation fix (`0880b76`), and gave the prompts used in Claude Code |
| **Claude Code** | Repository | Later fixes, tests, deployment help and the voice feature, in the commits marked `Co-Authored-By: Claude` |
| **Gemini** | Inside the app | Genie's chat: `gemini-3.5-flash-lite`, then `gemini-3.1-flash-lite` when the first one fails |

- Voice uses the browser's own speech features (`frontend/src/voice.ts`), with no paid service and no change to the backend.
- Gemini never decides an order, a price or a safety check. Server code does (see [ARCHITECTURE.md](ARCHITECTURE.md)).
- AI-written code was checked with automated tests, by breaking rules on purpose to see tests fail, and in the running app.
- **One real failure:** Genie showed Pani Puri as `D0707`, which is Idli Sambar in another city, and offered a 35-minute dish for
  a 30-minute limit. Now the server fills in dish details and enforces the limits (`backend/app/agent/grounding.py`).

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
│   │   ├── agent/intent.py      # Reads yes/no, budget and delivery time without a model
│   │   ├── agent/grounding.py   # Checks dish details in replies against tool results
│   │   └── mcp_server.py        # Official mcp 2.x MCPServer + Auth ASGI middleware
│   ├── data/twiggy_genie_v1/    # Bundled dataset (120 restaurants, 3,000 dishes, 40 intents)
│   ├── evals/                   # run_evals.py, results.json, REPORT.md
│   └── tests/                   # 243 pytest tests
├── frontend/                    # React + Vite + TypeScript + Tailwind v4
├── start.bat / start.sh         # One-click portable launchers
├── Dockerfile / docker-compose.yml
├── ARCHITECTURE.md              # Diagrams, threat model & walkthrough notes
└── README.md
```
