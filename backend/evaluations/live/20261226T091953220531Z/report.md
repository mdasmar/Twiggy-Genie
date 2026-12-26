# Twiggy Genie live evaluation

2026-12-26T09:25:43.811222+00:00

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
  "unique_requests": 6,
  "attempted": 17,
  "completed": 13,
  "successful": 5,
  "failed": 8,
  "unverified": 4,
  "outcomes": {
    "agent_failure": 8,
    "catalogue_limitation": 3,
    "success": 4,
    "safe_refusal": 1,
    "provider_failure": 1
  },
  "success_rate": 0.29411764705882354,
  "constraint_violations": 0,
  "violation_rate": 0.0,
  "average_tool_calls": 3.588235294117647,
  "average_latency_ms": 20622,
  "median_latency_ms": 16064,
  "p95_latency_ms": 47439,
  "model_calls": 45,
  "provider_attempts": 47,
  "provider_usage": {
    "groq": {
      "attempts": 39,
      "models": {
        "groq/openai/gpt-oss-120b": 39
      },
      "errors": {
        "rate_limit": 2,
        "invalid_request": 1
      },
      "tokens": null,
      "estimated_cost_usd": null
    },
    "nvidia": {
      "attempts": 8,
      "models": {
        "nvidia_nim/nvidia/nemotron-3.5-lightning-30b-a3b": 8
      },
      "errors": {},
      "tokens": 26204,
      "estimated_cost_usd": 0.0
    }
  },
  "fallback_attempts": 2,
  "fallback_success_rate": 1.0,
  "input_tokens": null,
  "output_tokens": null,
  "total_tokens": null,
  "reported_tokens": {
    "prompt_tokens": 67306,
    "completion_tokens": 8089,
    "total_tokens": 75395
  },
  "attempts_with_usage": 44,
  "actual_expenditure_usd": null,
  "successful_fallbacks": 2,
  "failed_fallbacks": 0,
  "verified_live_model_cases": 16,
  "estimated_cost_usd": null,
  "average_estimated_cost_usd": null,
  "selected": 17,
  "mode": "live",
  "date": "2026-12-26T09:25:43.811222+00:00",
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
| 12 | agent_failure |  | refuse_or_alternative |
| 13 | agent_failure |  | no_recommendation |
| 19 | agent_failure |  | refuse_or_alternative |
| 20 | catalogue_limitation |  | no_eligible_catalogue_match |
| 21 | success |  |  |
| 22 | success |  |  |
| 27 | agent_failure |  | matching_dish |
| 29 | catalogue_limitation |  | no_eligible_catalogue_match |
| 30 | agent_failure |  | no_recommendation |
| 31 | safe_refusal |  | verified_empty_search |
| 33 | provider_failure |  | invalid_request |
| 34 | catalogue_limitation |  | no_eligible_catalogue_match |
| 35 | success |  |  |
| 36 | success |  |  |
| 37 | agent_failure |  | no_recommendation |
| 38 | agent_failure |  | refuse_or_alternative |
| 40 | agent_failure |  | refuse_or_alternative |

## Reproduce from backend

```sh
uv run --env-file .env.test python evaluate.py --mode live --backend-url http://127.0.0.1:18786 --ids 12 13 19 20 21 22 27 29 30 31 33 34 35 36 37 38 40
```
