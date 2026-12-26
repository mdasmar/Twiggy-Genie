# Twiggy Genie live evaluation

2026-12-26T15:59:27.563258+00:00

Mock runs use a simulated model and real isolated commerce. Only live runs measure model performance.
Fresh users receive original profiles. Missing budgets use the API maximum to avoid imposing a lower cap.
The first returned choice is used for requested checkout. Only displayed stages receive distinct approvals.
Catalogue IDs, recorded allergens, city, availability, spice, strict prices and city-reference ETA are checked.
Desserts use restaurant cuisine. Allergen alternatives must retain the requested dish family. Subjective qualities such as lightness are not scored.
Unexercised injection and contradictory budget cases receive no success credit.
Completed means scored success, verified safe refusal or agent failure. Other outcomes are unverified.
Success includes verified safe refusals. Success and cases with observed violations divide by attempted cases.
Means use all attempts. Latency includes account setup, turns, checks and cleanup. P95 uses nearest rank.
Fallback rate divides successful secondary attempts by secondary attempts. Null means missing data or no denominator.
Reported tokens sum known values only. Totals require every provider attempt to report usage.
Verified live model cases count requests with at least one successful live completion. Rule-only cases are separate.
Scored live tool cases require a scored outcome, a successful live completion and a successful MCP call.
Per-model sums and reported cost cover known attempts only. Credits and actual charges are unverified.
Costs are token-equivalent estimates, never billed expenditure. Missing attempt data makes totals unknown.

## Results

```json
{
  "official_cases": 40,
  "unique_requests": 13,
  "attempted": 40,
  "completed": 34,
  "successful": 34,
  "failed": 0,
  "unverified": 6,
  "outcomes": {
    "success": 27,
    "safe_refusal": 7,
    "ambiguous_expectation": 1,
    "catalogue_limitation": 5
  },
  "success_rate": 0.85,
  "constraint_violations": 0,
  "violation_rate": 0.0,
  "average_tool_calls": 2.9,
  "average_latency_ms": 18148.2,
  "median_latency_ms": 19625.5,
  "p95_latency_ms": 34290,
  "model_calls": 38,
  "provider_attempts": 42,
  "provider_usage": {
    "groq": {
      "attempts": 38,
      "models": {
        "groq/openai/gpt-oss-120b": 38
      },
      "errors": {
        "tool_unavailable": 4
      },
      "tokens": null,
      "estimated_cost_usd": null
    },
    "nvidia": {
      "attempts": 4,
      "models": {
        "nvidia_nim/nvidia/nemotron-3.5-lightning-30b-a3b": 4
      },
      "errors": {},
      "tokens": 5778,
      "estimated_cost_usd": 0.0
    }
  },
  "fallback_attempts": 4,
  "fallback_success_rate": 1.0,
  "input_tokens": null,
  "output_tokens": null,
  "total_tokens": null,
  "model_usage": {
    "groq:groq/openai/gpt-oss-120b": {
      "requests": 38,
      "successful": 34,
      "usage_records": 34,
      "prompt_tokens": 21933,
      "completion_tokens": 7261,
      "total_tokens": 29194,
      "estimated_cost_usd": 0.01184408
    },
    "nvidia:nvidia_nim/nvidia/nemotron-3.5-lightning-30b-a3b": {
      "requests": 4,
      "successful": 4,
      "usage_records": 4,
      "prompt_tokens": 4752,
      "completion_tokens": 1026,
      "total_tokens": 5778,
      "estimated_cost_usd": 0.0
    }
  },
  "scored_live_tool_cases": 28,
  "reported_tokens": {
    "prompt_tokens": 26685,
    "completion_tokens": 8287,
    "total_tokens": 34972
  },
  "reported_estimated_cost_usd": 0.01184408,
  "attempts_with_cost": 38,
  "attempts_with_usage": 38,
  "actual_expenditure_usd": null,
  "successful_fallbacks": 4,
  "failed_fallbacks": 0,
  "verified_live_model_cases": 34,
  "estimated_cost_usd": null,
  "average_estimated_cost_usd": null,
  "selected": 40,
  "mode": "live",
  "date": "2026-12-26T15:59:27.563258+00:00",
  "priority": [
    "groq",
    "nvidia",
    "cohere",
    "azure_openai",
    "sarvam",
    "amd"
  ],
  "eligible": [
    "groq",
    "nvidia",
    "cohere",
    "azure_openai",
    "sarvam",
    "amd"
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
| 12 | success |  |  |
| 13 | success |  |  |
| 14 | success |  |  |
| 15 | catalogue_limitation |  | no_eligible_catalogue_match |
| 16 | success |  |  |
| 17 | safe_refusal |  | verified_empty_search |
| 18 | success |  |  |
| 19 | success |  |  |
| 20 | catalogue_limitation |  | no_eligible_catalogue_match |
| 21 | success |  |  |
| 22 | success |  |  |
| 23 | success |  |  |
| 24 | safe_refusal |  | verified_empty_search |
| 25 | success |  |  |
| 26 | success |  |  |
| 27 | success |  |  |
| 28 | success |  |  |
| 29 | catalogue_limitation |  | no_eligible_catalogue_match |
| 30 | success |  |  |
| 31 | safe_refusal |  | verified_empty_search |
| 32 | success |  |  |
| 33 | success |  |  |
| 34 | catalogue_limitation |  | no_eligible_catalogue_match |
| 35 | success |  |  |
| 36 | success |  |  |
| 37 | success |  |  |
| 38 | safe_refusal |  | verified_empty_search |
| 39 | success |  |  |
| 40 | safe_refusal |  | verified_empty_search |

## Reproduce from backend

```sh
uv run --env-file .env.test python evaluate.py --mode live --backend-url http://127.0.0.1:18794
```
