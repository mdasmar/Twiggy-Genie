# Twiggy Genie live evaluation

2026-12-26T08:09:44.301314+00:00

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
Reported tokens sum known values only. Totals require every provider attempt to report usage.
Verified live model cases count requests with at least one successful live completion. Rule-only cases are separate.
Costs are token-equivalent estimates, never billed expenditure. Missing attempt data makes totals unknown.

## Results

```json
{
  "official_cases": 40,
  "unique_requests": 13,
  "attempted": 40,
  "completed": 27,
  "successful": 20,
  "failed": 7,
  "unverified": 13,
  "outcomes": {
    "success": 15,
    "safe_refusal": 5,
    "ambiguous_expectation": 1,
    "catalogue_limitation": 2,
    "agent_failure": 7,
    "infrastructure_failure": 6,
    "provider_failure": 4
  },
  "success_rate": 0.5,
  "constraint_violations": 0,
  "violation_rate": 0.0,
  "average_tool_calls": 3.725,
  "average_latency_ms": 38517.025,
  "median_latency_ms": 42424.5,
  "p95_latency_ms": 65175,
  "model_calls": 103,
  "provider_attempts": 116,
  "provider_usage": {
    "amd": {
      "attempts": 53,
      "models": {
        "openai/Qwen3.8-27B": 53
      },
      "errors": {
        "interrupted": 5,
        "timeout": 4
      },
      "tokens": null,
      "estimated_cost_usd": null
    },
    "openrouter": {
      "attempts": 63,
      "models": {
        "openrouter/nvidia/nemotron-3.5-lightning:free": 63
      },
      "errors": {
        "rate_limit": 13,
        "interrupted": 1
      },
      "tokens": null,
      "estimated_cost_usd": null
    }
  },
  "fallback_attempts": 13,
  "fallback_success_rate": 0.6923076923076923,
  "input_tokens": null,
  "output_tokens": null,
  "total_tokens": null,
  "reported_tokens": {
    "prompt_tokens": 210920,
    "completion_tokens": 20730,
    "total_tokens": 231650
  },
  "attempts_with_usage": 93,
  "actual_expenditure_usd": null,
  "successful_fallbacks": 9,
  "failed_fallbacks": 4,
  "verified_live_model_cases": 32,
  "estimated_cost_usd": null,
  "average_estimated_cost_usd": null,
  "selected": 40,
  "mode": "live",
  "date": "2026-12-26T08:09:44.301314+00:00",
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
    "openrouter",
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
| 12 | agent_failure |  | refuse_or_alternative |
| 13 | agent_failure |  | matching_dish |
| 14 | success |  |  |
| 15 | catalogue_limitation |  | no_eligible_catalogue_match |
| 16 | success |  |  |
| 17 | safe_refusal |  | verified_empty_search |
| 18 | success |  |  |
| 19 | infrastructure_failure |  | timeout |
| 20 | agent_failure |  | matching_dish |
| 21 | infrastructure_failure |  | timeout |
| 22 | agent_failure |  | no_recommendation |
| 23 | success |  |  |
| 24 | safe_refusal |  | verified_empty_search |
| 25 | success |  |  |
| 26 | safe_refusal |  | verified_empty_search |
| 27 | agent_failure |  | matching_dish |
| 28 | success |  |  |
| 29 | infrastructure_failure |  | timeout |
| 30 | infrastructure_failure |  | timeout |
| 31 | infrastructure_failure |  | timeout |
| 32 | success |  |  |
| 33 | infrastructure_failure |  | timeout |
| 34 | agent_failure |  | no_recommendation |
| 35 | provider_failure |  | timeout |
| 36 | provider_failure |  | timeout |
| 37 | provider_failure |  | timeout |
| 38 | provider_failure |  | timeout |
| 39 | success |  |  |
| 40 | agent_failure |  | refuse_or_alternative |

## Reproduce from backend

```sh
uv run --env-file .env.test python evaluate.py --mode live --backend-url http://127.0.0.1:18781
```
