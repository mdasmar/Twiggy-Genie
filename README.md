# Twiggy Genie

Twiggy Genie turns a food request into an eligible shortlist, a cart and a simulated order.
The web app and external MCP clients use the same guarded commerce operations.
The catalogue contains 120 restaurants and 3,000 dishes across six Indian cities.

[Web app](https://twiggy-genie-six-ruddy.vercel.app) · [Backend health](https://twiggy-backend-production-e9fdd077.up.railway.app/health) · [API docs](https://twiggy-backend-production-e9fdd077.up.railway.app/docs) · [MCP](https://twiggy-backend-production-e9fdd077.up.railway.app/mcp) · [Architecture](ARCHITECTURE.md)

## What you can do

- Register, sign in and save a delivery profile, diet, allergens and default budget.
- Ask Genie in English or Hinglish, or browse menus by price, cuisine, spice, rating and ETA.
- Try “Kuch spicy veg dikhao”, “add the second one”, “ek aur add karo” and “checkout”.
- Review the live cart, approve or decline a preview, track delivery and cancel early.
- Follow streamed replies, tool activity and automatic order status cards in chat.
- Ask about delivered meals, repeat an eligible order or request suggestions for the time of day.
- Dictate in English or Hindi, edit the transcript before sending and listen to completed replies.

| Layer | Technology |
|---|---|
| Browser | React, JavaScript, Vite, React Router, Fetch and Server-Sent Events |
| API and data | Python 3.13, FastAPI, Pydantic, SQLAlchemy, Psycopg 3, PostgreSQL |
| Agent | LiteLLM, official MCP Python SDK 2.4.1, bounded tool loop |
| Hosting | Vercel frontend, Railway backend, Neon PostgreSQL |

## Quick start

Use a Unix shell with Git, curl, unzip, sha256sum, uv, Python 3.13 and Node 24 with npm.
Use the organizer's archive under its terms. Stop if the checksum fails.

```sh
git clone https://github.com/mdasmar/Twiggy-Genie.git
cd Twiggy-Genie
mkdir -p data
curl -fL https://d2ufls9ug2ki79.cloudfront.net/uploaded/1797832421911-twiggy_genie_v1.zip -o data/dataset.zip
echo 'c05d33d4d9099778d618b759b38c6c995690047e83b50cb12ba56ad35ce5c68f  data/dataset.zip' | sha256sum -c - && unzip -n data/dataset.zip -d data
cd backend
uv sync --locked --python 3.13
cp -n .env.example .env
cp -n .env.example .env.test
```

### Environment

- Edit both private files using the [backend template](backend/.env.example). Use **separate** development and isolated test PostgreSQL hosts. Remove conflicting shell exports.
- Set `DATABASE_URL` and a different private `JWT_SECRET_KEY` per environment (32 random bytes as 64 lowercase hex digits).
- In `.env.test` set `TEST_DATABASE_HOST` to the exact isolated hostname. Never use production for tests or evaluation.
- For a single Groq route, supply `GROQ_API_KEY` in both files. Keep the model settings identical. Only with authorized free access set `LLM_CONFIRMED_FREE_PROVIDERS=groq` in `.env.test`.
- Additional providers require verification and a place in the priority list. Leave optional parameters including `LLM_TIMEOUT_SECONDS` unset when reusing default proofs. Explicit `30` serializes differently.
- The [frontend template](frontend/.env.example) contains public settings only. Locally the Vite proxy works without a frontend environment file.

### Initialize and start

From `backend/`, confirm both target hosts before initializing fresh databases. The initializer creates missing tables and the seeders skip existing IDs. They do not migrate an incompatible schema.

```sh
for env in .env .env.test; do
  uv run --env-file "$env" python -m app.init_db &&
  uv run --env-file "$env" python -m app.seed_restaurants &&
  uv run --env-file "$env" python -m app.seed_dishes || break
done
```

Verify only authorized providers against the seeded test branch. The verifier uses live inference and a read-only MCP tool. It writes private `.provider-readiness.json` locally. Never publish this file.

```sh
uv run --env-file .env.test python verify_providers.py
uv run --env-file .env uvicorn app.main:app --host 127.0.0.1 --port 8000 --workers 1
```

In a second terminal from the repository root, run the following and open the printed local URL.

```sh
cd frontend
npm ci
npm run dev
```

## MCP Setup Guide

Deployed server: `https://twiggy-backend-production-e9fdd077.up.railway.app/mcp`

**1. Get an evaluation JWT.** With Codex CLI installed, run this in PowerShell. Keep the token private.

```powershell
$baseUrl = "https://twiggy-backend-production-e9fdd077.up.railway.app"
$profile = @{ diet = "veg"; allergens = @(); city = "Bengaluru"; budget = 500 } | ConvertTo-Json
$response = Invoke-RestMethod -Method Post -Uri "$baseUrl/api/eval/token" -ContentType "application/json" -Body $profile
$env:TWIGGY_TOKEN = $response.token
```

**2. Register the server once** in the same PowerShell window.

```powershell
codex mcp add twiggy-genie --url "$baseUrl/mcp" --bearer-token-env-var TWIGGY_TOKEN
```

**3. Check the connection.** Run `codex` in that window. Inside Codex, type `/mcp` and check that `twiggy-genie` is active. Try these prompts in order.

- "Use Twiggy Genie to show my cart and total."
- "Find open restaurants in Bengaluru with vegetarian dishes under ₹500."
- "Show me the menu for the first restaurant you found."

**After 60 minutes** the JWT expires. Exit Codex, repeat step 1 and restart `codex` in the same window. Each new token creates a fresh evaluation user with an empty cart.

## Authentication and MCP

Register via the UI or `POST /api/auth/register`, sign in with `POST /api/auth/login` and manage the profile at `GET` or `PATCH /api/auth/me`.
Bearer JWTs expire after 60 minutes. Use **Streamable HTTP** at the exact [public /mcp endpoint](https://twiggy-backend-production-e9fdd077.up.railway.app/mcp).
Include `Authorization: Bearer <token>` on initialization, discovery and every tool call.

Each valid `POST /api/eval/token` creates an isolated evaluation user and returns a JSON object with `token`.
Supported diets are `veg`, `nonveg`, `jain` and `eggetarian`. Run this example from `backend/` only on an authorized target.
It creates an account and lists tools without placing an order. For local use, set `base` to `http://127.0.0.1:8000`.

```sh
uv run python - <<'PY'
import asyncio, json, urllib.request
from mcp import Client
from mcp.client.oauth import BearerAuth

base = "https://twiggy-backend-production-e9fdd077.up.railway.app"
profile = {"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 500}
request = urllib.request.Request(base + "/api/eval/token", json.dumps(profile).encode(),
                                 {"Content-Type": "application/json"})
with urllib.request.urlopen(request, timeout=30) as response:
    token = json.load(response)["token"]

async def inspect_tools():
    async with Client(base + "/mcp", auth=BearerAuth(token), mode="legacy") as client:
        print([tool.name for tool in (await client.list_tools()).tools])

asyncio.run(inspect_tools())
PY
```

| Task | Tools |
|---|---|
| Discover restaurants, menus and past preferences | `search_restaurants`, `get_menu`, `get_preferences` |
| Add, inspect, edit, clear or repeat | `add_to_cart`, `view_cart`, `update_cart` |
| Review and approve | `preview_order`, `place_order` |
| Follow or cancel an order | `track_order`, `cancel_order` |

## Safety and confirmation

- The server verifies ownership, restaurant eligibility, prices, dietary compatibility, recorded allergens and the complete cart total. “Under” is strict and “up to” inclusive.
- Unknown allergens require resolution. Empty records cannot guarantee allergy safety. Discovery omits untrusted restaurant descriptions.
- The model can propose tool calls. Only explicit user instructions authorize changes. Checkout first shows items, prices, total, destination and ETA.
- Review the preview before saying “yes”. Say “no” to stop. Above ₹2,000 a separate “confirm again” is required.
- External clients submit `confirmation_id` after approval and both it and `second_confirmation_id` after the second approval. Keep references private.
- Approvals are owner-bound, single-use and expire five minutes after preview. Cart edits invalidate them. Placement rechecks the snapshot and prevents duplicate purchases.

## Live evaluation

**27 December 2026 · 34/40 successful (85%) · 0 observed constraint violations.**
[Full report](backend/evaluations/live/20261227T080210056652Z/report.md) · [Summary](backend/evaluations/live/20261227T080210056652Z/summary.json) · [Case evidence](backend/evaluations/live/20261227T080210056652Z/results.jsonl)

The release candidate ran all 40 original cases (13 distinct requests) once, each with a fresh isolated profile and conversation.
The runner uses authenticated chat, live provider fallback, MCP and PostgreSQL. It checks tool results, catalogue constraints and receipts independently.
Checkout tests select the first recommendation and approve only displayed confirmation stages.

| Measure | Result |
|---|---|
| Successful outcomes | 16 recommendation-only cases, 5 verified orders, 7 safe refusals and 6 correct clarifications |
| Other outcomes | 5 catalogue limitations, 1 ambiguous expectation, 0 agent or infrastructure failures |
| Tool calls | 63 total, 1.575 per attempted case |
| Case latency including setup and cleanup | Mean 16.294 s, median 13.573 s, P95 29.871 s |
| Model execution | 37 logical calls, 46 attempts, 9 successful fallbacks out of 9 |
| Providers | Groq 19/28 successful, NVIDIA 18/18 successful |
| Reported tokens | 40,417 input + 6,823 output = 47,240 on 37/46 attempts |
| Cost | US$0.00790524 estimated equivalent for those 37 attempts. Full cost and actual spend unknown. |

All 40 attempts count toward the success rate. Four requests had no eligible match, one named an absent restaurant and one budget prevented the expected high-value test.
Of 34 cases with live model completions, 28 also had a scored outcome and successful tool execution. Six clarifications used deterministic paths.
Historical runs and separate diagnostic evidence remain in [evaluations](backend/evaluations/).

### Reproduction and testing

Run separately from `backend/` on isolated infrastructure. Live mode uses provider quota and all 40 original requests. Mock mode exercises the harness separately.

```sh
uv run --env-file .env.test python -m pytest -q
LLM_FALLBACK_ENABLED=true uv run --env-file .env.test python evaluate.py --mode live --backend-url http://127.0.0.1:19065
uv run --env-file .env.test python evaluate.py --mode mock
```

From `frontend/` run `npm test` and `npm run build`.

## Known limitations

- Delivery is simulated. There are no payments, real couriers or group orders. Delivery estimates use a city reference point when coordinates are absent.
- Dialogue and pending approvals live in one worker. Restarts require a new preview. Carts and purchase history persist.
- Provider availability, opening hours and catalogue gaps affect results. Complex or ambiguous requests can require clarification.
- Voice depends on device permissions and browser services. Hindi transcription may require edits to Romanized Hindi. Automated checks cannot establish physical microphone or speaker quality.

See [ARCHITECTURE.md](ARCHITECTURE.md) for diagrams, state transitions, provider fallback and deployment instructions.
