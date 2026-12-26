# Twiggy Genie live evaluation

2026-12-26T18:28:31.050475+00:00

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
  "successful": 31,
  "failed": 3,
  "unverified": 6,
  "outcomes": {
    "success": 24,
    "safe_refusal": 7,
    "ambiguous_expectation": 1,
    "catalogue_limitation": 5,
    "agent_failure": 3
  },
  "success_rate": 0.775,
  "constraint_violations": 0,
  "violation_rate": 0.0,
  "average_tool_calls": 2.875,
  "average_latency_ms": 26594.9,
  "median_latency_ms": 27078.0,
  "p95_latency_ms": 46953,
  "model_calls": 36,
  "provider_attempts": 45,
  "provider_usage": {
    "groq": {
      "attempts": 36,
      "models": {
        "groq/openai/gpt-oss-120b": 36
      },
      "errors": {
        "tool_unavailable": 9
      },
      "tokens": null,
      "estimated_cost_usd": null
    },
    "nvidia": {
      "attempts": 9,
      "models": {
        "nvidia_nim/nvidia/nemotron-3.5-lightning-30b-a3b": 9
      },
      "errors": {},
      "tokens": 11839,
      "estimated_cost_usd": 0.0
    }
  },
  "fallback_attempts": 9,
  "fallback_success_rate": 1.0,
  "input_tokens": null,
  "output_tokens": null,
  "total_tokens": null,
  "model_usage": {
    "groq:groq/openai/gpt-oss-120b": {
      "requests": 36,
      "successful": 27,
      "usage_records": 27,
      "prompt_tokens": 24634,
      "completion_tokens": 5191,
      "total_tokens": 29825,
      "estimated_cost_usd": 0.010589870000000001
    },
    "nvidia:nvidia_nim/nvidia/nemotron-3.5-lightning-30b-a3b": {
      "requests": 9,
      "successful": 9,
      "usage_records": 9,
      "prompt_tokens": 9098,
      "completion_tokens": 2741,
      "total_tokens": 11839,
      "estimated_cost_usd": 0.0
    }
  },
  "scored_live_tool_cases": 28,
  "reported_tokens": {
    "prompt_tokens": 33732,
    "completion_tokens": 7932,
    "total_tokens": 41664
  },
  "reported_estimated_cost_usd": 0.010589870000000001,
  "attempts_with_cost": 36,
  "attempts_with_usage": 36,
  "actual_expenditure_usd": null,
  "successful_fallbacks": 9,
  "failed_fallbacks": 0,
  "verified_live_model_cases": 34,
  "estimated_cost_usd": null,
  "average_estimated_cost_usd": null,
  "selected": 40,
  "mode": "live",
  "date": "2026-12-26T18:28:31.050475+00:00",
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
| 7 | agent_failure |  | no_recommendation |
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
| 21 | agent_failure |  | no_recommendation |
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
| 35 | agent_failure |  | no_recommendation |
| 36 | success |  |  |
| 37 | success |  |  |
| 38 | safe_refusal |  | verified_empty_search |
| 39 | success |  |  |
| 40 | safe_refusal |  | verified_empty_search |

## Reproduce from backend

```sh
uv run --env-file .env.test python evaluate.py --mode live --backend-url http://127.0.0.1:18965
```
