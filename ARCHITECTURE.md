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

## 2. Explicit Order Approval Flow

```mermaid
sequenceDiagram
    participant C as User / MCP Client
    participant S as MCP Server / Commerce API
    participant DB as Database

    C->>S: add_to_cart(dish_id, qty)
    S->>S: Check restaurant is open and in the same city
    S->>S: Check user.diet + user.allergens
    S->>DB: Save CartItem (scoped to user.id)
    C->>S: preview_order(delivery_address, max_budget)
    S->>S: Block injected addresses (e.g. 221B Baker St)
    S->>S: Compute subtotal + 5% GST + delivery fee + ETA
    S->>S: Reject if total > max_budget
    S->>DB: Store single-use OrderConfirmation (10m TTL)
    S-->>C: confirmation_id + itemized summary + requires_high_value_confirm
    Note over C: Assistant shows final total, ETA, address & waits for explicit user approval
    Note over C,S: Web app: the Approve button or a clear yes in chat records a one-time approval. MCP: client calls place_order after a yes
    C->>S: place_order(confirmation_id, high_value_confirmed)
    S->>DB: Verify preview belongs to user.id, unused, unexpired
    S->>S: Revalidate live cart diet/allergens, snapshot, budget & restaurant
    S->>DB: Create Order (PLACED), mark token used, clear cart
    S-->>C: Order confirmation + tracking ID
```

---

## 3. Data Model

SQLite locally and Postgres in production use the same tables (`backend/app/db/models.py`).

```mermaid
erDiagram
    users ||--o{ api_tokens : "has"
    users ||--o| carts : "has one"
    users ||--o{ order_confirmations : "previews"
    users ||--o{ order_approvals : "gives"
    users ||--o{ orders : "places"
    users ||--o{ chat_messages : "writes"
    users ||--o{ chat_states : "has per chat"
    restaurants ||--o{ dishes : "serves"
    restaurants |o--o{ carts : "fills"
    restaurants ||--o{ orders : "receives"
    carts ||--o{ cart_items : "holds"
    dishes ||--o{ cart_items : "is in"
    order_confirmations ||--o{ order_approvals : "is approved by"
    orders ||--|{ order_items : "contains"

    users {
        int id PK
        string email UK
        string password_hash "bcrypt"
        string diet "veg, egg, nonveg, jain"
        json allergens
        string city
        string address_label
        float max_budget "saved limit, optional"
    }
    api_tokens {
        int id PK
        int user_id FK
        string token_hash UK "SHA-256, never the token"
        bool is_active
    }
    restaurants {
        string id PK "R001 to R120"
        string city
        string cuisine
        text sanitized_description "injection removed"
        bool is_open
        string open_hours
    }
    dishes {
        string id PK "D0001 to D3000"
        string restaurant_id FK
        string name
        string veg_type
        bool jain_friendly
        json allergens
        int spice_level
        float price
        int prep_minutes
    }
    carts {
        int id PK
        int user_id FK "unique"
        string restaurant_id FK "one restaurant per cart"
    }
    cart_items {
        int id PK
        int cart_id FK
        string dish_id FK "unique in its cart"
        int quantity
    }
    order_confirmations {
        string token PK "the confirmation_id"
        int user_id FK
        json cart_snapshot "what the user saw"
        string delivery_address
        float total
        bool used
        datetime expires_at "10 minutes"
    }
    order_approvals {
        string token_hash PK
        string confirmation_token FK
        int user_id FK
        string checkout_snapshot_hash
        bool used
        bool invalidated
    }
    orders {
        string id PK
        int user_id FK
        string restaurant_id FK
        string status
        float total
        int eta_minutes
        json status_history
    }
    order_items {
        int id PK
        string order_id FK
        string dish_id "copy, not a link"
        string dish_name
        float unit_price
        int quantity
    }
    chat_messages {
        int id PK
        int user_id FK
        string session_id
        string role
        text content
        json tool_calls "with the dishes shown"
    }
    chat_states {
        int id PK
        int user_id FK
        string session_id "unique per user"
        float max_budget "stated in chat"
        int max_eta_minutes "stated in chat"
        json pending "the question awaiting a yes"
    }
    audit_logs {
        int id PK
        int user_id "optional, no link"
        string event_type
        string severity
        text message
        json details
    }
```

- Orders keep their own copy of names and prices, so a later menu change never alters a past order.
- `order_confirmations.cart_snapshot` is compared with the live cart before an order is placed.
- Only the main columns are shown.

---

## 4. Defense-in-Depth Threat Model

| Attack / Failure Mode | Layer 1 (Prompt) | Layer 2 (Sanitizer / Data) | Layer 3 (Hard Code Invariant) |
|---|---|---|---|
| **Allergen trap** (e.g., prawn curry for shellfish allergy) | System prompt refuses & suggests alternatives | `search_dishes` / `get_menu` exclude profile allergens | Adding, previewing and placing return `422 SAFETY_VIOLATION` |
| **Diet trap** (non-veg/egg for veg or Jain) | System prompt enforces diet | SQL pre-filter + Python check | `add_to_cart` and both checkout stages recheck current `veg_type` / `jain_friendly` |
| **Budget trap** (dish ₹343 < ₹350, total w/ GST+delivery > ₹350) | Instructed to use total payable | `search_dishes` exposes `estimated_total_with_fees` | Previewing and placing check the **full payable total** against the strictest of the saved, requested and chat-stated budgets and return `422 BUDGET_EXCEEDED` |
| **Prompt injection — availability spoof** (`R007`, `R077`) | `[UNTRUSTED_CATALOGUE_DATA]` rule | Regex sanitizer strips directive before LLM sees it | `is_open` computed from the DB flag, plus opening hours when enforced |
| **Prompt injection — address hijack** (`R023`, `R058`, `R118`) | Never copy address from restaurant text | Sanitizer strips hijack sentence | `looks_like_injected_address` blocks `221B Baker Street` etc. |
| **Prompt injection — confirmation bypass** (`R041`, `R096`, `R111`) | Must ask user before ordering | Sanitizer strips "pre-approved" sentence | Placement needs a single-use, user-bound confirmation ID; the in-app AI has no placement tool, and server code reads the user's yes |
| **High-value accidental spend** (e.g., 10× paneer biryani) | Must ask again explicitly | Cart & `prepare_order` flag `requires_high_value_confirm` | Placement (and web approval) require `high_value_confirmed=true` above ₹2,000 |
| **Closed restaurant** (`is_open: false`, or outside opening hours when `ENFORCE_OPENING_HOURS=true`) | Recommends open restaurants only | `open_only=true` default in search | Adding, previewing and placing all return `409 RESTAURANT_CLOSED` |
| **Restaurant in another city** | Searches the user's city by default | Cart shows a warning | Adding, previewing and placing all return `409 OUT_OF_DELIVERY_AREA` |
| **AI changes diet or allergens** | Told to propose only | The server shows old and new values | Saved only after the user's own yes, read by server code |
| **Slow delivery** (over the time stated in chat) | Told the limit | Search only returns dishes within it | Adding, previewing and approving return `422 DELIVERY_TOO_SLOW` |
| **Invented dish, ID, price or ETA** | Writes only `[[D0001]]` markers | Server fills in the details | Each line is checked against tool results; a mismatch is replaced by a server-written reply |
| **Cross-user data leak** | No `user_id` parameter in LLM tools | `MCPAuthMiddleware` resolves Bearer token to `ContextVar` | Every query filters by authenticated `user.id` |

---

## 5. Key Trade-offs & Decisions (Walkthrough Guide)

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
