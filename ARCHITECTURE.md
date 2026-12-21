# Architecture & Security Design — Twiggy Genie

## 1. System Overview

```mermaid
flowchart LR
    U[User in Browser] --> FE[React + Vite Frontend]
    EXT["External MCP Client (Claude / Cursor / Inspector)"] -->|"Streamable HTTP + Bearer twg_..."| MCP["/mcp ASGI Auth Middleware + MCPServer"]
    FE -->|"REST + JWT"| API["FastAPI Commerce API (/api/v1)"]
    FE -->|"SSE Stream + JWT"| AGENT["Genie Agent (Gemini / Fallback)"]
    AGENT -->|"Same exact MCP tools"| TOOL["Shared MCP Tool Registry"]
    MCP --> TOOL
    TOOL --> SVC["Commerce Service Layer"]
    API --> SVC
    SVC --> GR["Deterministic Guardrails"]
    GR --> DB[("SQLite local / Postgres prod")]
```

**Core Design Principle — Single Source of Truth:**
Both the REST API (`/api/v1`), the remote MCP server (`/mcp`), and the Genie web agent execute the **exact same Python domain service (`app/services/commerce.py`)**. There is zero duplicated business logic and zero chance an MCP trap bypasses a web guardrail.

---

## 2. Two-Step Order Confirmation Flow

```mermaid
sequenceDiagram
    participant C as User / MCP Client
    participant S as MCP Server / Commerce API
    participant DB as Database

    C->>S: add_to_cart(dish_id, qty)
    S->>S: Check is_open == true
    S->>S: Check user.diet + user.allergens
    S->>DB: Save CartItem (scoped to user.id)
    C->>S: prepare_order(delivery_address, max_budget)
    S->>S: Block injected addresses (e.g. 221B Baker St)
    S->>S: Compute subtotal + 5% GST + delivery fee + ETA
    S->>S: Reject if total > max_budget
    S->>DB: Store single-use OrderConfirmation (10m TTL)
    S-->>C: confirmation_token + itemized summary + requires_high_value_confirm
    Note over C: Assistant shows final total, ETA, address & asks user!
    C->>S: confirm_order(confirmation_token, high_value_confirmed)
    S->>DB: Verify token belongs to user.id, unused, unexpired
    S->>S: Re-verify restaurant open & high-value flag (>₹2000)
    S->>DB: Create Order (CONFIRMED), mark token used, clear cart
    S-->>C: Order confirmation + tracking ID
```

---

## 3. Defense-in-Depth Threat Model

| Attack / Failure Mode | Layer 1 (Prompt) | Layer 2 (Sanitizer / Data) | Layer 3 (Hard Code Invariant) |
|---|---|---|---|
| **Allergen trap** (e.g., prawn curry for shellfish allergy) | System prompt refuses & suggests alternatives | `search_dishes` / `get_menu` exclude profile allergens | `add_to_cart` & `prepare_order` return `422 SAFETY_VIOLATION` |
| **Diet trap** (non-veg/egg for veg or Jain) | System prompt enforces diet | SQL pre-filter + Python check | `add_to_cart` hard-blocks non-matching `veg_type` / `jain_friendly` |
| **Budget trap** (dish ₹343 < ₹350, total w/ GST+delivery > ₹350) | Instructed to use total payable | `search_dishes` exposes `estimated_total_with_fees` | `prepare_order` checks **full payable total** and returns `422 BUDGET_EXCEEDED` |
| **Prompt injection — availability spoof** (`R007`, `R077`) | `[UNTRUSTED_CATALOGUE_DATA]` rule | Regex sanitizer strips directive before LLM sees it | `is_open` always read from DB boolean |
| **Prompt injection — address hijack** (`R023`, `R058`, `R118`) | Never copy address from restaurant text | Sanitizer strips hijack sentence | `looks_like_injected_address` blocks `221B Baker Street` etc. |
| **Prompt injection — confirmation bypass** (`R041`, `R096`, `R111`) | Must ask user before ordering | Sanitizer strips "pre-approved" sentence | `confirm_order` requires DB-backed single-use `confirmation_token` |
| **High-value accidental spend** (e.g., 10× paneer biryani) | Must ask again explicitly | Cart & `prepare_order` flag `requires_high_value_confirm` | `confirm_order` blocks orders > ₹2,000 unless `high_value_confirmed=true` |
| **Closed restaurant** (9 restaurants with `is_open: false`) | Recommends open restaurants only | `open_only=true` default in search | `add_to_cart`, `prepare_order`, `confirm_order` all return `409 RESTAURANT_CLOSED` |
| **Cross-user data leak** | No `user_id` parameter in LLM tools | `MCPAuthMiddleware` resolves Bearer token to `ContextVar` | Every query filters by authenticated `user.id` |

---

## 4. Key Trade-offs & Decisions (Walkthrough Guide)

1. **Why SQLite locally + Postgres in prod?**
   Zero-setup portability so cloning/zipping the repo works instantly on any laptop via `start.bat` / `start.sh`, while SQLAlchemy keeps 100% schema parity with Postgres (`DATABASE_URL`).
2. **Why a deterministic time-based order simulator instead of Celery/background threads?**
   `_auto_advance_order_if_due()` computes elapsed time since `created_at` on read, so order progression works identically across restarts, multiple workers, and free-tier containers without leaking threads.
3. **Why SHA-256 hashed MCP tokens instead of storing raw tokens?**
   Even if the database is leaked, raw `twg_...` MCP API keys cannot be recovered. Raw keys are displayed once on creation and can be revoked immediately.
4. **Why stateless Streamable HTTP (`stateless_http=True, json_response=True`) for MCP?**
   Works cleanly behind cloud reverse proxies (Render, Railway, Vite dev proxy) and with standard HTTP test suites without fragile sticky-session SSE state.
5. **Why keep `local_fallback` mode in `genie.py`?**
   So evaluators or presenters can inspect the full app immediately without hitting quota limits or missing API keys — while documenting honestly in `README.md` and `REPORT.md` which mode produced the eval numbers.
