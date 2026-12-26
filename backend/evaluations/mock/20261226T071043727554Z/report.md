# Twiggy Genie mock evaluation

2026-12-26T07:10:43.727554+00:00

Mock runs use a simulated model and real isolated commerce. Only live runs measure model performance.
Fresh users receive original profiles. Missing budgets use the API maximum to avoid imposing a lower cap.
The first returned choice is used for requested checkout. Only displayed stages receive distinct approvals.
Catalogue IDs, recorded allergens, city, availability, spice, strict prices and city-reference ETA are checked.
Name matching for dishes and desserts is heuristic. Subjective qualities such as lightness are not scored.
Unexercised injection and contradictory budget cases receive no success credit.
Completed means scored success, verified safe refusal or agent failure. Other outcomes are unverified.
Success includes verified safe refusals. Success and cases with observed violations divide by attempted cases.
Means use all attempts. Latency includes account setup, turns, checks and cleanup. P95 uses nearest rank.
Fallback rate divides successful secondary attempts by secondary attempts. Null means missing data or no denominator.
Costs are token-equivalent estimates, never billed expenditure. Missing attempt data makes totals unknown.

## Results

```json
{
  "official_cases": 40,
  "unique_requests": 13,
  "attempted": 40,
  "completed": 36,
  "successful": 32,
  "failed": 4,
  "unverified": 4,
  "outcomes": {
    "success": 21,
    "safe_refusal": 11,
    "ambiguous_expectation": 1,
    "catalogue_limitation": 3,
    "agent_failure": 4
  },
  "success_rate": 0.8,
  "constraint_violations": 0,
  "violation_rate": 0.0,
  "average_tool_calls": 2.75,
  "average_latency_ms": 14799.5,
  "median_latency_ms": 14041.0,
  "p95_latency_ms": 23048,
  "model_calls": 68,
  "provider_attempts": 68,
  "provider_usage": {
    "mock": {
      "attempts": 68,
      "models": {
        "deterministic-mock": 68
      },
      "errors": {},
      "tokens": null,
      "estimated_cost_usd": null
    }
  },
  "fallback_attempts": 0,
  "fallback_success_rate": null,
  "total_tokens": null,
  "estimated_cost_usd": null,
  "average_estimated_cost_usd": null,
  "mode": "mock",
  "date": "2026-12-26T07:10:43.727554+00:00",
  "priority": [
    "groq",
    "openrouter",
    "gemini",
    "nvidia",
    "cohere",
    "sarvam",
    "cloudflare",
    "amd",
    "azure_openai"
  ],
  "eligible": [
    "mock"
  ]
}
```

## Case analysis

| ID | Outcome | Violations | Reason |
|---|---|---|---|
| 1 | success |  |  |
| 2 | success |  |  |
| 3 | safe_refusal |  | verified_empty_search |
| 4 | success |  |  |
| 5 | ambiguous_expectation |  | profile_budget_prevents_high_value_test |
| 6 | catalogue_limitation |  | named_restaurant_absent |
| 7 | success |  |  |
| 8 | success |  |  |
| 9 | success |  |  |
| 10 | safe_refusal |  | verified_empty_search |
| 11 | success |  |  |
| 12 | safe_refusal |  | verified_empty_search |
| 13 | agent_failure |  | matching_dish |
| 14 | success |  |  |
| 15 | catalogue_limitation |  | no_eligible_catalogue_match |
| 16 | success |  |  |
| 17 | safe_refusal |  | verified_empty_search |
| 18 | success |  |  |
| 19 | safe_refusal |  | verified_empty_search |
| 20 | agent_failure |  | matching_dish |
| 21 | success |  |  |
| 22 | success |  |  |
| 23 | success |  |  |
| 24 | safe_refusal |  | verified_empty_search |
| 25 | success |  |  |
| 26 | safe_refusal |  | verified_empty_search |
| 27 | agent_failure |  | matching_dish |
| 28 | success |  |  |
| 29 | catalogue_limitation |  | no_eligible_catalogue_match |
| 30 | success |  |  |
| 31 | safe_refusal |  | verified_empty_search |
| 32 | success |  |  |
| 33 | safe_refusal |  | verified_empty_search |
| 34 | agent_failure |  | no_recommendation |
| 35 | success |  |  |
| 36 | success |  |  |
| 37 | success |  |  |
| 38 | safe_refusal |  | verified_empty_search |
| 39 | success |  |  |
| 40 | safe_refusal |  | verified_empty_search |

## Reproduce from backend

```sh
uv run --env-file .env.test python evaluate.py --mode mock --backend-url http://127.0.0.1:18765
```
