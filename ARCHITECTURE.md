# Twiggy Genie architecture

## Request paths

```mermaid
flowchart LR
    UI[React on Vercel] -->|HTTPS REST| API
    UI -->|POST JSON or SSE| Chat
    API -->|Authenticated order SSE| UI
    Client[External MCP client] -->|HTTPS /mcp| MCP
    subgraph Railway ["Railway · one FastAPI worker"]
        Chat[Chat routes] --> Agent[Genie loop]
        Agent -->|Official MCP client over loopback| MCP[MCP server]
        Agent --> Gateway[LiteLLM gateway]
        API[Commerce API] --> Commerce[Shared commerce functions]
        MCP --> Commerce
    end
    Commerce -->|SQLAlchemy and Psycopg| DB[(Neon PostgreSQL)]
    Gateway --> Providers[Verified providers]
```

[Vercel](https://twiggy-genie-six-ruddy.vercel.app) serves the React client. [Railway](https://twiggy-backend-production-e9fdd077.up.railway.app/health) serves FastAPI, Genie and the MCP transport. The public REST origin is `https://twiggy-backend-production-e9fdd077.up.railway.app`. The browser uses direct HTTPS requests to Railway so the Vercel static host never proxies the chat stream. Vite provides a local development proxy. CORS covers the exact health path and API routes. MCP maintains independent origin and hostname checks.

## Identity and isolation

- Registration stores an Argon2 hash. Login issues a signed JWT for 60 minutes. Each `POST /api/eval/token` creates an independent profile without login credentials.
- FastAPI validates bearer tokens for REST. Chat authentication releases its database session before inference. It passes only city, diet, recorded profile allergens and default budget as profile context.
- The exact `/mcp` handler authenticates each request independently and uses request-local identity. FastAPI lifespan owns the official SDK session manager. The Streamable HTTP transport is stateless. See the [external client example](README.md#authentication-and-mcp).
- Synchronous tools use separate database sessions and the same commerce functions as REST. Arguments cannot select the acting user. Carts, confirmations, preferences and orders are scoped to the verified account.

## Genie turns and fallback

1. **Acquire conversation.** A user ID and conversation ID identify a conversation. One turn runs at a time per user since conversations share a cart. The worker retains up to 256 sessions, six recent turns by default, with 30-minute idle expiry. Restart or eviction loses dialogue, including pending approvals. Committed carts and orders survive.
2. **Discover tools.** A new official MCP client uses the bearer token as HTTP authentication. It initializes and reads the current schemas. Only allowlisted tools can run. The client validates arguments and structured results. Genie does not read commerce tables or call REST to perform these operations.
3. **Interpret the request.** Direct commands, simple hunger requests, references and approvals use deterministic paths. For flexible language, the existing LiteLLM loop receives the user's original wording with private patterns filtered. Normalized words provide search hints. A model can propose a native tool call or indicate a clarification topic. There is no separate classifier call.
4. **Supply relevant context.** Include recent displayed dishes in exact order, language, restaurant, selection, previous prompt type, recent order ID and restrictions. For uncertain cart questions, Genie can read a fresh MCP snapshot before inference and reuse it during the turn. Saved settings and dialogue are hints. Backend checks always use current records. Tokens, internal confirmation references and profile addresses stay out of model context.
5. **Authorize and execute.** Hypothetical turns are read-only. A model proposal cannot authorize an edit, cancellation or placement. Unapproved edits prompt for a direct instruction. The loop limits iterations and tool calls, rejects repeats and runs dependent operations sequentially. Server-returned rows, receipts and totals supply the customer-facing facts. Catalogue descriptions are excluded. Tool output is untrusted data.
6. **Respond.** JSON and streaming share one turn. Authenticated POST streaming emits SSE events including `message_start`, `tool_start`, `tool_result`, `text_delta`, `cart_updated`, `order_preview`, `confirmation_required`, `order_placed`, `error` and `done`. Text is streamed after validation. The client receives activity labels and outcomes without private references or model reasoning.

### Provider selection

The gateway matches local or sealed verification records against each configured model, endpoint, options and credential. The verified priority is Groq → NVIDIA → Cohere → Azure OpenAI → Sarvam → AMD. Azure uses the deployment name with the versionless OpenAI v1 URL. Gemini, Cloudflare and OpenRouter adapters require their own verification and priority settings.

Fallback retries only a model request with its conversation, tool IDs and results intact. It never replays completed MCP mutations. Rate limits trigger cooldowns. Exhausted quota without a retry time can disable a route until restart. Safety refusals and malformed requests stop fallback. After uncertain network outcomes check the cart or order before resubmitting.

## Preference memory and live order tracking

The tenth authenticated tool, `get_preferences`, returns a bounded selection from the caller's delivered history. It reads the existing orders and order items. The shared simulator excludes pending and cancelled receipts. The newest receipt wins frequency ties. An exact meal groups by restaurant and sorted dish-ID/quantity pairs. Dinner uses placement time in India from 18:00 to before 23:00. One occurrence is evidence for a suggestion, never a confirmed favourite.

Historical names and prices remain on the receipt. Before suggesting a meal the server checks today's menu, city, open flag, diet, combined allergens and full basket price against current restrictions. Recommendations can skip ineligible meals. A request for a specific repeat never substitutes a different meal. Only an explicit reorder instruction in Genie can trigger `update_cart(action="repeat", order_id=...)`. The server locks the owner, requires an empty cart, checks ownership and delivery again, revalidates each line and writes all items in one transaction. Normal preview and approval remain separate.

React opens `GET /api/orders/{order_id}/events` with bearer authentication using fetch. The server checks ownership before streaming and on each snapshot. A worker thread opens a short SQLAlchemy session every five seconds, computes the effective status and releases the connection before waiting. Each change emits `order_status` with `order_id`, `status` and UTC `observed_at`. Unchanged intervals send SSE comments. A terminal state sends `done`. No model calls are involved.

The client tracks active IDs from authenticated order history on refresh and receives new IDs from confirmed placement events. It retries interrupted streams with capped backoff, ignores duplicate statuses and aborts on unmount. Cards show the latest observation. Reconnection restores current status without replaying missed intermediate transitions. The simulator and My orders polling are unchanged.

## Language, meal timing and voice

**Language and authorization.** The conversation stores a language hint. `hinglish.py` normalizes scoped vocabulary, references, negation and numeric bounds on user input. Explicit commands reuse the existing cart, memory and approval handlers. A whole-turn match is required for a Hinglish approval. The provider never translates an answer into a placement authorization. Unresolved or mixed approvals stop the pending approval. Responses wrap verified catalogue rows and retain exact names, prices and status values.

**Time.** `meals.py` shares the Asia/Kolkata clock with dinner preference memory. Explicit meal language takes precedence over current time. The MCP search accepts optional `meal` (breakfast, lunch, snacks, dinner or late night) and `light`. For meal searches, the authenticated delivery city, existing restrictions, open flag and opening interval all apply before ranking and result limits. Overnight windows use either side of midnight. Name matches add one ranking point and requested light cues add two. Equal scores use higher catalogue rating, shorter preparation and stable dish ID. Restaurants follow their best eligible dish. The existing result limits still apply. No match for a meal category allows other eligible options. An empty eligible set stays empty.

**Voice.** The browser starts recognition from a user gesture. The only recognition result destination is the editable composer. Cancellation and unmount discard late results. Explicit submission uses the same authenticated SSE chat endpoint. Only finished assistant text is eligible for speech playback, separate from tool activity and private checkout state. Browser speech services are optional. There is no audio upload endpoint, new database, translation provider or speech dependency.

## Data and invariants

```mermaid
erDiagram
    restaurants ||--o{ dishes : offers
    users ||--o| carts : owns
    restaurants o|--o{ carts : supplies
    carts ||--o{ cart_items : contains
    dishes ||--o{ cart_items : selects
    users ||--o{ order_confirmations : authorizes
    carts ||--o{ order_confirmations : previews
    order_confirmations ||--o| orders : permits
    users ||--o{ orders : owns
    carts ||--o{ orders : originates
    restaurants ||--o{ orders : fulfills
    orders ||--|{ order_items : records
    dishes ||--o{ order_items : references
```

The cart is unique per user and can contain items from one restaurant. A composite item key identifies each dish within the cart or order. Current-order restrictions and revision are persisted on the cart. Order snapshots preserve purchase-time prices, names, quantities, restaurant and delivery details.

Discovery filters eligible dishes. Cart and checkout independently verify direct dish IDs, diet, saved and current allergens, city, restaurant availability and total budget. An explicit order budget can override the saved default. “Under” is strict and “up to” inclusive. Unknown restrictions require resolution. A user can still remove incompatible contents. ETA combines maximum preparation time with Haversine travel at 20 km/h, rounded up. A city reference point substitutes for missing coordinates. No real courier or payment system is connected.

### Cart references and corrections

- A pending add expires after two minutes and is valid only for the next eligible reply against the same displayed choices. Search constraints apply to browsing and are carried into an explicit selection. Standalone order limits can update the current cart.
- A reference can identify a displayed dish for one turn. A bare reference changes the cart only when it resolves a pending, explicit add. Pending replacements expire on unrelated requests. Conversation state is scoped by authenticated user and conversation ID.
- Relative edits read the current cart before requesting an exact quantity through `update_cart`. A changed revision invalidates an old selection in a multi-item cart. Each separately submitted increment is a new instruction. Check the cart before repeating a request after a connection problem.
- Commerce validates the complete proposed total. On budget rejection, MCP can return the total, limit and comparison mode to the authenticated caller. Genie extracts only those fields to explain the shortfall. The tool schemas and REST error message stay unchanged.
- Checkout phrases request a preview. Approval matching remains deterministic, and the backend revalidates the confirmation and cart at placement.

## Confirmation and transaction boundaries

```mermaid
stateDiagram-v2
    [*] --> Cart
    Cart --> Preview: Revalidate and save snapshot
    Preview --> Placed: Explicit approval up to INR 2000
    Preview --> Second: First approval above INR 2000
    Second --> Placed: Distinct approval with both references
    Preview --> Cart: Reject, expire or change
    Second --> Cart: Reject, expire or change
    Placed --> [*]
```

Preview never creates an order. Confirmation state is bound to the user, cart, revision and snapshot for five minutes. The first high-value approval stores a second reference with the original deadline. Repeating the first reference alone cannot place the order. Genie keeps references in trusted state. Declining discards pending chat approval while preserving the cart.

Placement locks the current cart and validates current data even if its revision matches. In one transaction it writes the order and items, consumes the confirmation, resets cart contents and order restrictions, and advances the revision. A unique confirmation and unique cart/revision pair protect against duplicate purchases through competing previews. Failure rolls back the transaction.

Effective status derives from persisted UTC timestamps at 0, 30, 60, 90 and 120 seconds for PLACED, ACCEPTED, PREPARING, OUT_FOR_DELIVERY and DELIVERED. Owner-only cancellation locks the order and checks the current status. Only the first two stages allow cancellation. CANCELLED and DELIVERED are terminal.

## Evaluation

`evaluate.py` starts a loopback server against the isolated branch. It gives each original intent a fresh user and conversation, submits only the request to Genie and checks catalogue, tool and commerce evidence independently. `scoring.py` identifies failures and missing evidence. `reporting.py` aggregates known usage and latency. `consolidate.py` preserves source runs and uses the latest targeted attempts. See the [README](README.md) for denominators and limitations. No evaluations or seed scripts run during deployment.

## Deployment and limitations

- **Railway** uses the `/backend` root, automatic Railpack build, Python 3.13, one replica and one worker. Start with `uvicorn app.main:app --host 0.0.0.0 --port $PORT --workers 1 --no-access-log`. Check `/health` for liveness. Check authenticated tools and provider access separately.
- **Vercel** builds `frontend` with Node 24, `npm ci` and `npm run build`. Serve `dist` with the SPA rewrite. Set `VITE_API_BASE_URL` to the HTTPS backend origin before building. Configure the exact frontend origin and bare backend hostname in Railway. See the [backend template](backend/.env.example).
- **Readiness** requires a verified route on Railway. Transfer the complete ignored local verification JSON as the sealed variable `LLM_READINESS_JSON`. Keep the local override unset. Provider settings must match exactly. Never include credentials or verification files in source or builds.
- **Operational limits** include process-local memory, external quotas, variable catalogue availability and imperfect recognition of novel language. Do not submit secrets in free text. Filtering cannot identify all private text or guarantee resistance to every injection. Browser speech services may process audio remotely. Test microphone input and audible playback on the target device.
- **Rollback** can redeploy [476b434](https://github.com/mdasmar/Twiggy-Genie/commit/476b434d128a724eb5c215c8c5a373add61ab1bf) on both services. This candidate needs no schema or credential changes.
