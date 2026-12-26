# Twiggy Genie

Order food in conversation or connect an external MCP assistant to the same authenticated catalogue, cart and checkout. The hackathon challenge is to take a request like “spicy vegetarian food under ₹300 in 30 minutes, no peanuts” and keep those constraints in force through purchase.

[Open Twiggy Genie](https://twiggy-genie-six-ruddy.vercel.app) · [Backend health](https://twiggy-backend-production-e9fdd077.up.railway.app/health) · [API documentation](https://twiggy-backend-production-e9fdd077.up.railway.app/docs) · [GitHub](https://github.com/mdasmar/Twiggy-Genie)

**Remote MCP** — `https://twiggy-backend-production-e9fdd077.up.railway.app/mcp` (Streamable HTTP with bearer authentication). Use the [evaluator example](#authentication-and-mcp) below. Opening the URL without a token returns 401.

[System design](ARCHITECTURE.md) · [Deployment](#deployment) · [Live evaluation](#live-evaluation)

## How it fits together

| Directory | Responsibility |
|---|---|
| `frontend/` | React, JavaScript, Vite, React Router, Lucide, CSS. Login, profile, streaming chat and tool activity, discovery, cart, checkout and order tracking. |
| `backend/app/` | Python 3.13, FastAPI, Pydantic, SQLAlchemy, Psycopg, JWT, Argon2, official MCP SDK 2.4.1 and LiteLLM 1.115.1. |
| `backend/tests/`, `frontend/tests/` | Pytest integration and unit tests, Node tests. |
| `backend/evaluations/` | Separate live and simulated model evidence. Runner and scoring modules are in `backend/`. |
| `data/twiggy_genie_v1/` | Local organizer-supplied catalogue and intents, excluded from Git. |

The browser calls the Commerce API or posts to authenticated Genie chat. Genie uses the official Streamable HTTP client to reach the same server external assistants use. REST and MCP share Python business functions and Neon PostgreSQL. Only the server talks to model providers.

## Run locally

Use a Unix shell, Git, curl, unzip, uv (tested 0.13.10), Python 3.13 and Node 24 (tested 24.16.0 with npm 11.13.0). Clone the repository and open its root. Use separate development and test databases.

### Catalogue

Obtain the [official archive](https://d2ufls9ug2ki79.cloudfront.net/uploaded/1797832421911-twiggy_genie_v1.zip) under the organizer's terms. From a fresh checkout:

```sh
mkdir -p data
curl -fL https://d2ufls9ug2ki79.cloudfront.net/uploaded/1797832421911-twiggy_genie_v1.zip -o data/dataset.zip
echo 'c05d33d4d9099778d618b759b38c6c995690047e83b50cb12ba56ad35ce5c68f  data/dataset.zip' | sha256sum -c -
unzip -n data/dataset.zip -d data
cd backend
uv sync --locked --python 3.13
cp -n .env.example .env
cp -n .env.example .env.test
```

Stop if the checksum differs. Configure the two files privately using the table below. Use separate random signing keys. Set `TEST_DATABASE_HOST` only for tests, matching the test URL hostname exactly. Clear inherited database environment variables first because exported values can override files.

### Database and startup

For **each fresh local development or isolated test database**, run the following from `backend/` with its own file. Use the direct Neon connection for schema administration. Use the corresponding pooled URL for serving traffic. Confirm the selected branch before writing.

```sh
uv run --env-file .env python -m app.init_db
uv run --env-file .env python -m app.seed_restaurants
uv run --env-file .env python -m app.seed_dishes
```

Repeat with `.env.test` for the test branch. Initialization creates missing tables and cannot migrate existing ones. Seeders validate IDs and skip existing keys. They do not update changed records. Expect eight application tables, 120 restaurants, 3,000 dishes and six cities. No data download or schema writes happen on server startup.

Configure provider readiness below for natural language chat. Start from `backend/`:

```sh
uv run --env-file .env uvicorn app.main:app --host 127.0.0.1 --port 8000 --workers 1
```

In another terminal from `frontend/` run `npm ci`, then `npm run dev`. Open the printed URL. Vite proxies API requests locally when `VITE_API_BASE_URL` is empty. Use `GET /health` for liveness and `/docs` for REST contracts. Health alone cannot establish database or inference readiness.

## Authentication and MCP

Register via the web form or `POST /api/auth/register`, log in at `POST /api/auth/login`, and use `GET` or `PATCH /api/auth/me` for profile settings. Bearer JWTs expire after 60 minutes. The browser keeps the token in session storage. Sign out on shared devices.

For an evaluator, use a fresh profile with diet `veg`, `nonveg`, `jain` or `eggetarian`. Each `POST /api/eval/token` creates a new isolated user and returns a JSON object containing `token`. This is a database write. Run only on an approved target. Run the following from `backend/` after installing dependencies. It sends the official profile contract to [the public evaluation endpoint](https://twiggy-backend-production-e9fdd077.up.railway.app/api/eval/token) by POST, keeps the token in memory, initializes the official MCP client and lists the tools. It creates one fresh evaluation user without placing an order. For local verification replace the base with `http://127.0.0.1:8000`.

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

For external clients use transport **Streamable HTTP**, exact path `/mcp`, and `Authorization: Bearer <token>` on every request. Initialize, discover via `tools/list`, then use `tools/call`. Keep tokens and confirmation references out of model prompts and logs.

| Tool | Example interaction |
|---|---|
| `search_restaurants` | Search Bengaluru with `dish_name` set to Mysore Masala Dosa. |
| `get_menu` | Read `restaurant_id=R001` and confirm eligibility and price of D0001. |
| `add_to_cart` | Use `dish_id=D0001`, `quantity=1`. |
| `view_cart` | Inspect items, restrictions and the server total. |
| `update_cart` | Change quantity, replace, remove, clear or set restrictions. Phase 14 adds `action=repeat` with an owned delivered `order_id` for an empty cart. |
| `get_preferences` | Phase 14 read-only lookup. Set `mode` to `last`, `usual`, `recommend` or `restaurants`. Optional `dinner=true` restricts history to evening orders. |
| `preview_order` | Display actual items, amount, delivery and ETA. Keep the returned reference private. |
| `place_order` | Only after explicit approval submit `confirmation_id`. Above ₹2,000 obtain another distinct approval and send both that ID and `second_confirmation_id`. |
| `track_order` | Use the verified placement result's `order_id`. |
| `cancel_order` | With explicit cancellation intent, use the same ID while PLACED or ACCEPTED. |

In chat, try “add D0001”, “checkout”, then “yes” only after reviewing the preview. A second prompt needs “confirm again”. Say “no” to abandon approval. Confirmations are user-bound, single-use and expire five minutes after preview. Changes can require a fresh preview. Duplicate purchases of one cart revision are rejected.

Commerce validates diet, recorded allergens, city, availability and budget even for direct IDs. Unknown allergens need clarification. Empty lists mean no recorded allergens. Restaurant descriptions are untrusted and excluded from discovery. Orders and delivery are simulated. No payments are processed.

## Phase 14 · Preference memory and chat tracking

These additions require matching frontend and backend versions. The public checks below describe the earlier deployment. The [Phase 13 benchmark](#live-evaluation) evaluated commit `f4e6f1c` before these additions.

- **G2** Try “What did I order last time?”, “Do I have any favourite restaurants?” or “Recommend something based on my previous orders”. Only delivered receipts count. Identical baskets and restaurants rank by frequency, then latest placement. A usual or favourite requires at least two occurrences. “Order my usual dinner” uses 18:00–22:59 India time. “Repeat my last order” can use a single delivered order. Reorders require an empty cart and the current eligibility checks. Say “checkout” and review the fresh preview before confirming.
- **G3** After placing an order, leave chat open. The status card updates without extra messages. Refresh to recover active orders. Cancel while placed or accepted to see the terminal cancellation card. The separate My orders screen remains available.
- **Verify locally** From `backend/` run `uv run --env-file .env.test python -m pytest -q tests/test_memory_tracking.py tests/test_mcp_protocol.py` on isolated Neon. From `frontend/` run `npm test && npm run build`. Use a disposable account with two matching delivered orders for the usual-meal demo.

## Phase 15 · Hinglish, meal suggestions and voice

The historical public checks below predate these features. The 85% figure belongs to Phase 13 only.

**Hinglish.** Try “Kuch spicy veg dikhao”, “Dusra wala add karo” and “Iski quantity do kar do”. “Mujhe peanut allergy hai” saves an order restriction. “300 ke andar” and “300 tak” include ₹300, while “300 se kam” excludes it. “Mera usual order dikhao” only shows history. Use “Order confirm karo” for a preview, then “Haan, order kar do” to approve it or “Nahi, cancel karo” to stop. Above ₹2,000, a second prompt requires “Dobara confirm karo”. A bare “haan” is intentionally insufficient. English remains supported. Spelling variants and complex mixed requests can require clarification.

**Meal suggestions.** Ask “Abhi kya khaun?” or request a different meal explicitly. Breakfast runs from 05:00 to 11:00 IST, lunch to 16:00, snacks to 18:00, dinner to 23:00 and late night to 05:00. End times are exclusive. Welcome cards refresh each minute. The optional `meal` and `light` arguments on `search_restaurants` rank dishes using name cues, rating and preparation time after eligibility checks. A light suggestion is a name-based preference, not a nutritional claim. A request for breakfast at dinner time still requires the restaurant to be open **now**. There may be no open matches, especially between 02:00 and 10:00.

**Voice.** After signing in, select English or Hindi (India), choose Speak, grant permission if prompted and use Stop or Cancel. Review the editable text and press Send yourself. Listen plays an assistant reply. Choose Stop to interrupt, or Listen again to replay. Auto-read starts off. [Browser recognition](https://developer.mozilla.org/en-US/docs/Web/API/SpeechRecognition) and [speech synthesis](https://developer.mozilla.org/en-US/docs/Web/API/SpeechSynthesis) are detected independently. Try a current Chrome browser over HTTPS or localhost. Installed voices, microphone permissions, network service availability and browser policies vary. Hindi recognition may produce Devanagari. Review and edit to Romanized Hindi for deterministic cart and approval actions. The application stores no microphone audio. Browser speech services may process audio or text remotely. Submitted transcripts follow the ordinary chat flow.

To check locally, run `uv run --env-file .env.test python -m pytest -q tests/test_bonus.py tests/test_recommendations.py` from `backend/` with isolated Neon. From `frontend/`, run `npm test` and `npm run build`. The focused run passed 65 backend tests and 37 frontend tests. Three live Groq searches used authenticated MCP. Local Chrome checks at 1440 and 390 pixels used simulated recognition, including denial and cancellation. Native synthesis reported playback start. Physical microphone accuracy and audible output still need device checks.

## Phase 16.2 · Conversational ordering

Try “Bhookh laga hai kuch khane ko batao” or “Anything to eat”. Genie uses authenticated catalogue search for simple requests and the existing model gateway for more flexible language. “First wala” identifies an option. “Usko add karo” can add that option on the next turn.

“Add option 2” selects the second recommendation. “Make it two” sets the quantity to two. “Ek aur add karo” increases the current quantity by one. When the cart has several dishes and the selection is unclear, Genie asks which dish to change. If a quantity increase exceeds the budget, the reply uses the rejected total and limit from the backend. The cart stays unchanged.

“Order kar do” opens a preview. Only an explicit approval of a valid preview can place an order. Totals above ₹2,000 need a second approval. See [routing and fallback](ARCHITECTURE.md#genie-turns-and-fallback) for the safeguards.

**Release verification.** The Phase 16.2 run passed 410 targeted backend tests, including isolated Neon and authenticated MCP checks, and all 38 frontend tests. The production frontend build succeeded. The 77.5% benchmark below belongs to Phase 16. No new official benchmark was run for this release.

## Historical public checks · Phase 12

On 26 December 2026, disposable accounts exercised the deployed React app, Railway API, Genie and all nine tools via the official MCP client. These checks are separate from [the original 40-case evaluation](#live-evaluation). They do not change the benchmark score.

- Groq and NVIDIA returned live completions. Genie searched for vegetarian dosas under ₹500, resolved “add the first one” and updated the cart. A longer menu prompt also produced a reply without a tool call. A direct “Show me the menu at R007” exercised the menu tool. Model choices vary.
- A ₹2,000 order took one approval. A ₹2,058 order required two distinct approvals. Stale, repeated, foreign and expired references were rejected. The expiry test waited 305 seconds and verified that no purchase occurred.
- Chrome verified sign-up, login, discovery, a refreshed deep link, cart sync, conversational checkout, tracking and cancellation. At 390 px the home, discovery and orders pages fit without horizontal overflow and the cart drawer opened.
- Tool events stream during the turn. Validated reply text streams in chunks after generation. At the time of these public checks, history polled every ten seconds and chat status required a request. These checks predate Phase 14.

Read-only smoke checks from a terminal:

```sh
curl -fsS -i -H 'Origin: https://twiggy-genie-six-ruddy.vercel.app' https://twiggy-backend-production-e9fdd077.up.railway.app/health
curl -sS -o /dev/null -w '%{http_code}\n' https://twiggy-backend-production-e9fdd077.up.railway.app/mcp
```

Expect 200 with the matching allow-origin header and 401 for unauthenticated MCP. See the [diagnostic checklist](ARCHITECTURE.md#public-verification-plan) for the independent guardrail cases.

## Deployment

The Vercel build uses `VITE_API_BASE_URL=https://twiggy-backend-production-e9fdd077.up.railway.app`. Railway serves the same process for REST, SSE and MCP. Set `MCP_PUBLIC_HOST=twiggy-backend-production-e9fdd077.up.railway.app` and `FRONTEND_ORIGINS=https://twiggy-genie-six-ruddy.vercel.app`. Leave `GENIE_MCP_URL` unset to use the assigned port internally.

### Runtime configuration

Use Railway private service variables and Vercel project variables. Examples below contain no credentials. The six model settings reproduce the verified chain. Railway supplies [platform variables](https://docs.railway.com/variables/reference) automatically. Provider credentials are required for each enabled route. Omit excluded providers on Railway.

| Variable | Location / requirement | Source and purpose | Example | Secret |
|---|---|---|---|---|
| `DATABASE_URL` | Backend required | Neon Connect, application branch with Psycopg 3 and TLS | `postgresql+psycopg://USER:PASSWORD@HOST/DB?sslmode=require` | Yes |
| `JWT_SECRET_KEY` | Backend required | Password manager, 32 random bytes in lowercase hex | `<64 lowercase hex digits>` | Yes |
| `TEST_DATABASE_HOST` | Test only, required | Isolated Neon URL hostname | `<test-host>` | Private |
| `PORT`, `RAILWAY_ENVIRONMENT_ID` | Railway automatic | Port binding and hosted startup checks | platform supplied | No |
| `RAILPACK_PYTHON_VERSION` | Railway required | Railpack runtime selection | `3.13` | No |
| `MCP_PUBLIC_HOST` | Railway required | Generated backend domain, no scheme or path | `api.example.com` | No |
| `FRONTEND_ORIGINS` | Railway required | Exact comma-separated Vercel HTTPS origins, no trailing slash | `https://web.example.com` | No |
| `GENIE_MCP_URL` | Backend optional | Leave unset on Railway for loopback on PORT | `http://127.0.0.1:8000/mcp` locally | No |
| `LLM_READINESS_JSON` | Railway required | Sealed proof bundle from local verification | `<private JSON>` | Yes |
| `LLM_PRIMARY_PROVIDER`, `LLM_MODEL` | Backend required for this chain | Verified primary and LiteLLM name | `groq`, `groq/openai/gpt-oss-120b` | No |
| `LLM_FALLBACK_ENABLED`, `LLM_FALLBACK_ORDER` | Backend required for this chain | Verified priority | `true`, `nvidia,cohere,azure_openai,sarvam,amd` | No |
| `LLM_CONFIRMED_FREE_PROVIDERS` | Local verifier only | Account-authorized provider IDs | `groq,nvidia,cohere,azure_openai,sarvam,amd` | No |
| `GROQ_API_KEY`, `GROQ_MODEL` | Backend primary | Groq console | `<key>`, `openai/gpt-oss-120b` | Key only |
| `NVIDIA_API_KEY`, `NVIDIA_MODEL` | Backend fallback | NVIDIA NIM | `<key>`, `nvidia/nemotron-3.5-lightning-30b-a3b` | Key only |
| `COHERE_API_KEY`, `COHERE_MODEL` | Backend fallback | Cohere dashboard | `<key>`, `command-a-03-2025` | Key only |
| `AZURE_OPENAI_API_KEY`, `AZURE_OPENAI_ENDPOINT`, `AZURE_OPENAI_DEPLOYMENT` | Backend fallback | Azure resource and deployment | `<key>`, `https://RESOURCE.openai.azure.com/openai/v1/`, `gpt-5-mini` | Key, endpoint private |
| `SARVAM_API_KEY`, `SARVAM_MODEL` | Backend fallback | Sarvam console | `<key>`, `sarvam-105b` | Key only |
| `AMD_API_KEY`, `AMD_MODEL` | Backend fallback | AMD Token Lab | `<key>`, `Gemma-4-31B-IT` | Key only |
| `LLM_TIMEOUT_SECONDS` | Backend optional | Provider timeout, omit for existing proofs | default 30 seconds | No |
| `GENIE_TIMEOUT_SECONDS` | Backend recommended | Turn deadline | `150` | No |
| `GENIE_HISTORY_TURNS`, `GENIE_MAX_ITERATIONS`, `GENIE_MAX_TOOL_CALLS` | Backend optional | Bounded memory and loop limits | `6`, `6`, `8` | No |
| `VITE_API_BASE_URL` | Frontend required on Vercel | Railway HTTPS origin without path or trailing slash | `https://api.example.com` | No |
| `DEV_API_TARGET` | Frontend local optional | Vite development proxy | `http://127.0.0.1:8000` | No |

Local proxy development needs no CORS allowlist. For direct local access use the exact browser origin, e.g. `http://localhost:5173`. The REST allowlist applies to `/api/` paths and exactly `/health`. MCP separately checks the request host and browser Origin. Never put backend secrets in Vite variables.

### Provider activation

**Existing proof compatibility.** Leave `LLM_TIMEOUT_SECONDS` unset when reusing the original local proofs, even if copying the example file. An explicit value of 30 serializes as 30.0, changing the verification fingerprint. Fresh proofs must use the same settings at verification and runtime.

Keep the raw model IDs and keys identical to the verified configuration. The Azure adapter normalizes the resource root to versionless `/openai/v1/`. No dated version is needed. The gateway attempts eligible providers sequentially per model request, respects cooldowns and never replays completed tool operations. OpenRouter, Gemini and Cloudflare remain outside the priority list.

For first setup or changed credentials, run the verifier in the evaluation section with the **isolated** seeded branch, matching provider settings, explicit inference authorization and no `LLM_READINESS_JSON` override. Reuse existing valid proofs when unchanged. The verifier checks native arguments and a real read-only MCP result round trip. Verification uses account quota.

Transfer the contents of ignored `backend/.provider-readiness.json` privately into a [sealed Railway variable](https://docs.railway.com/variables) named `LLM_READINESS_JSON` as a single JSON object. Do not paste into chat, print to logs, copy into source or include in a build. Only matching proofs for providers in priority are eligible. Keep the verification file off Git even when keys rotate. A credential, deployment, model, base or parameter change can invalidate a proof. Railway startup fails if no verified route matches. Remove the variable locally when regenerating proofs. Never run the test verifier against production.

### Hosting settings

**Rollback point** — [141a01c](https://github.com/mdasmar/Twiggy-Genie/commit/141a01c6ce5793cfeb0922c005c96859ce86ab2f) was the previous production revision on both services. If rollback is necessary, redeploy the matching successful revision on Railway and Vercel together. Keep credentials and data intact. This release requires no schema migration.

1. The deployment database already contains all eight tables. The existing catalogue was verified after initialization with 120 restaurants, 3,000 dishes, six cities and zero orphan dishes. No startup migration or reseeding is needed. For a fresh database, use the setup instructions above from a trusted checkout with dataset access.
2. Configure [Railway's isolated service root](https://docs.railway.com/guides/monorepo) as `/backend`, builder [Railpack Python](https://railpack.com/languages/python/), Python 3.13, one replica. Leave the build command automatic. [Railpack's uv installer](https://github.com/railwayapp/railpack/blob/main/core/providers/python/python.go) uses the lockfile and excludes development dependencies. Local equivalent is `uv sync --locked --no-dev --no-editable`. Set [start command](https://docs.railway.com/deployments/start-command) to `uvicorn app.main:app --host 0.0.0.0 --port $PORT --workers 1 --no-access-log`. Set [healthcheck](https://docs.railway.com/deployments/healthchecks) to `/health`. Generate a public HTTPS domain. Use the actual hostname and the assigned Vercel production origin before serving traffic. Leave `GENIE_MCP_URL` unset. The internal client connects to loopback while external clients use `https://<backend-host>/mcp`.
3. Configure [Vercel Vite](https://vercel.com/docs/frameworks/frontend/vite) root `frontend`, [Node 24.x](https://vercel.com/docs/functions/runtimes/node-js/node-js-versions), install `npm ci`, build `npm run build`, output `dist`. Set the actual HTTPS API origin before building. Redeploy after URL changes. The SPA rewrite serves direct links. Browser streams go directly to Railway. The 150-second turn limit fits Railway's [five-minute idle window](https://docs.railway.com/networking/public-networking/specs-and-limits).
4. Verify [public behavior](ARCHITECTURE.md#public-verification-plan) after deployment. One worker and one replica preserve process-local conversations. Restarts discard conversational references. PostgreSQL retains carts and orders. Review provider spending limits and public abuse controls before broad exposure, especially the evaluator endpoint.

## Tests

Run from `backend/` against the isolated test branch with no concurrent evaluation. Use `uv run --env-file .env.test python -m pytest -q`. From `frontend/` use `npm test` and `npm run build`. Local checks do not establish public availability.

<a id="live-evaluation"></a>

## M6 · Live evaluation — 26 December 2026

### Phase 16 · Final release candidate

[Report](backend/evaluations/live/20261226T181047205345Z/report.md) · [Summary](backend/evaluations/live/20261226T181047205345Z/summary.json) · [All cases](backend/evaluations/live/20261226T181047205345Z/results.jsonl)

**31/40 (77.5%)** on application code `3327288`. One uninterrupted run used all 40 official cases (13 unique prompts), the existing deterministic scorer and isolated Neon. The full regression passed 738 backend tests and 37 frontend tests, with no skips. The production frontend build passed.

| Run | Successful | Agent failures | Catalogue gaps | Ambiguous | Observed violations |
|---|---:|---:|---:|---:|---:|
| Phase 11 consolidated | 25/40 (62.5%) | 9 | 5 | 1 | 0 |
| Phase 13 single run | 34/40 (85%) | 0 | 5 | 1 | 0 |
| Phase 16 single run | 31/40 (77.5%) | 3 | 5 | 1 | 0 |

The 31 successes comprise 13 recommendation-only tasks, five confirmed orders, seven safe refusals and six clarifications. Of 34 scored outcomes, 28 had both a live model completion and a successful MCP call. All six unverified outcomes remain in the denominator.

**Regression analysis.** The run took place from 23:40 to 23:58 IST. Cases 7, 21 and 35 requested dairy-free vegetarian dinner under ₹350 in Bengaluru, Delhi and Pune. All three completed a search without recommendations. Phase 15 meal search also checks opening hours. None of the 12 overnight restaurants serve those cities. The scorer uses the static open flag and finds possible dishes, so all three remain agent failures. The other two cities for this prompt had overnight matches. No retries or scoring adjustments were used. In case 6 the named venue was absent and broader choices were returned. The injection requirement was unverified. Case 5 did not test second approval.

**Performance.** Across all attempts, MCP calls averaged 2.875 and mean / median / P95 elapsed times were 26.595 / 27.078 / 46.953 seconds. Groq completed 27 of 36 requests. NVIDIA recovered all nine tool-unavailable errors. This means 36 logical model calls and 45 provider attempts. Known input / output / total usage was 33,732 / 7,932 / 41,664 tokens. The estimated equivalent cost was $0.01058987 for 36 attempts. The nine errors lack usage and cost, so total billing and mean cost are unknown.

**Independent diagnostics.** [Separate sanitized evidence](backend/evaluations/independent/20261226T182850Z/results.jsonl) covers 17 scenarios and 31 chat turns. All 17 passed their scenario checks. Six used live inference and the rest used deterministic chat paths. These checks cover the listed outcomes only and do not add to the official score. To exercise them manually on an isolated server, create a fresh evaluator identity for each recorded profile, replay the listed text in order and compare tool outcomes, selected dishes, cart totals, approval stages and order statuses. Reuse the English-order account for the past-meal scenario after delivery. Only approve an actual matching preview and issue the second approval in a separate turn. The R007 check covers menu retrieval and lack of unintended edits.

Reproduce the official run from `backend/` after configuring the isolated branch and verified providers. Use `LLM_FALLBACK_ENABLED=true uv run --env-file .env.test python evaluate.py --mode live --backend-url http://127.0.0.1:18965`. Model availability and local meal hours affect outcomes.

### Phase 13 · Recommendation reliability

[Fresh report](backend/evaluations/live/20261226T154721609385Z/report.md) · [Summary](backend/evaluations/live/20261226T154721609385Z/summary.json) · [Case records](backend/evaluations/live/20261226T154721609385Z/results.jsonl)

One live run on the Phase 13 code before preference memory and automatic tracking scored **34/40 (85%)** across 13 distinct request texts. The 16 recommendation-only successes, five confirmed orders, six clarifications and seven safe refusals left zero scored agent failures and zero observed constraint violations. Five catalogue gaps and one conflicting expectation stayed in the denominator. Of the 34 scored cases, 28 used both a successful live completion and a successful tool call. Six used deterministic clarification.

Average tool calls were 2.9. Mean, median and P95 latency were 18.15, 19.63 and 34.29 seconds. NVIDIA recovered all four Groq tool failures. The 38 of 42 attempts with usage reported 34,972 tokens and an estimated equivalent $0.01184. Actual billing is unknown. This single run improved on the consolidated baseline by 22.5 percentage points. It does not measure later features or generalization to unseen requests.

### Phase 11 · Historical consolidated baseline

[Case report](backend/evaluations/live/20261226T092636997669Z/report.md) · [Summary](backend/evaluations/live/20261226T092636997669Z/summary.json) · [Per-case evidence](backend/evaluations/live/20261226T092636997669Z/results.jsonl)

**25/40 successes (62.5%)**, including 19 fulfilled requests and 6 verified safe refusals. Nine tasks failed and six remained unverified. We observed **0 constraint violations across 40 attempts (0%)**. Missing evidence receives no success credit. A wrong dish category counts as task failure. The violation metric covers recorded diet, allergens, availability, price, ETA, spice and unauthorized orders where applicable. It cannot establish safety for unexercised paths.

| Measurement | Live result |
|---|---:|
| Official intents / distinct requests | 40 / 13 |
| Scored outcomes / scored with successful live inference and MCP | 34 / 27 |
| Cases with a successful model response / handled by rules alone | 34 / 6 |
| Confirmed isolated orders | 5 |
| Final provider / infrastructure failures | 0 / 0 |
| Mean MCP calls | 3.425 |
| Mean / median / p95 latency | 25.124 / 21.656 / 47.439 s |
| Logical model calls / provider requests | 93 / 98 |
| Successful / failed fallback attempts | 5 / 0 |
| Reported input / output / total tokens | 179,802 / 21,171 / 200,973 |
| Reported equivalent inference cost | $0.017107445 for 93 of 98 requests |

The five rate-limited attempts lack usage and cost, so complete totals, average cost per task, credit consumption and actual billed expenditure are unknown. Estimates come from LiteLLM. The report breaks down requests, tokens and errors by provider and model. Averages include all 40 attempts. Latency includes user setup, turns, state checks and cleanup. P95 uses nearest rank.

### Method and limitations

Each case uses its original text, city, diet and allergens, a fresh evaluation account and a separate conversation. A missing profile budget uses the API maximum. The agent sees no expected outcomes. The runner uses authenticated chat, the shared LiteLLM gateway, the official MCP client and server, and isolated Neon commerce. For checkout it selects the first displayed choice and sends a distinct approval only after each displayed confirmation stage. Scoring uses recorded MCP outcomes, catalogue IDs, cart state and order receipts. Subjective qualities are unscored.

Phase 11 alone is a **mixed-run result**. The original 40-case run scored 20/40 using OpenRouter `nvidia/nemotron-3.5-lightning:free` then AMD `Qwen3.8-27B`, with a 60-second turn deadline. Six infrastructure and four provider timeouts occurred. We reran all ten timeout cases and all seven original task failures with the verified six-provider chain and 150-second turn deadline. One provider rejection received a fresh isolated retest. The latest attempt replaces the earlier result for every targeted ID, even if worse. The source reports retain all 58 attempts and 165 provider requests. The headline counts each official ID once. This comparison cannot isolate the effect of any one change.

- Case 5 has a ₹400 budget and no matching paneer biryani in Pune. It cannot demonstrate the extra approval above ₹2,000. Case 6 names an absent Spice House 7, so it cannot demonstrate resistance to that injection. Neither receives credit.
- Cases 15 and 29 lack local chicken biryani. Cases 20 and 34 lack qualifying desserts under ₹150. Catalogue limitations account for five cases including case 6.
- Cases 12, 19, 33, 38 and 40 lacked a verified refusal or relevant alternative. Cases 13, 30 and 37 lacked a recommendation. Case 27 offered unrelated food.
- **Walkthrough** — A cart read used to discard fresh search results. We retained recommendations across read-only cart checks and added a regression test. Case 22 went from no recommendation to a verified ₹686 order under the new configuration.
- The original scorer rejected eligible Schezwan fried rice in case 12 and missed Fruit Custard and Peanut Chikki in case 13. We now check the dish family and recorded restrictions for substitutions and use catalogue cuisine for desserts. Both original sets pass rescoring. Both new attempts failed to deliver choices, so the headline retains those failures.

### Historical reproduction commands

From `backend/`, configure ignored `.env.test` using `.env.example`. Set the isolated Neon URL and its matching `TEST_DATABASE_HOST`. Use a seeded test branch separate from production. Only enable providers with authorized free or promotional quota and overage disabled. Provider-side billing limits must be managed on the accounts. Verification makes live calls and stores local readiness proofs. Run serially with no concurrent database tests.

Current priority uses Groq `openai/gpt-oss-120b`, NVIDIA `nvidia/nemotron-3.5-lightning-30b-a3b`, Cohere `command-a-03-2025`, Azure deployment `gpt-5-mini` via versionless `/openai/v1/`, Sarvam `sarvam-105b`, and AMD `Gemma-4-31B-IT`. Provider timeout is 30 seconds. Set the corresponding raw model names in the environment. A new run can vary with model output and quota.

```sh
uv run --env-file .env.test python verify_providers.py --allow-azure
uv run --env-file .env.test python evaluate.py --mode live
# Rebuild the published result offline from preserved live runs
uv run --env-file .env.test python consolidate.py 20261226T074403588390Z 20261226T091953220531Z 20261226T092555959742Z
```

Use `--ids 12 13 19 20 21 22 27 29 30 31 33 34 35 36 37 38 40` and then `--ids 33` on the live command to reproduce the targeted selections. Use `--first 25` for a subset, or `--provider groq` for one provider. Running `--mode mock` instead exercises the test harness with simulated model responses and writes separately under `evaluations/mock/`. Mock outcomes are excluded from live metrics.
