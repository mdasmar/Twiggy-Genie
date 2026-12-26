# Twiggy Genie live evaluation

2026-12-26T09:26:18.031607+00:00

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
  "unique_requests": 1,
  "attempted": 1,
  "completed": 1,
  "successful": 0,
  "failed": 1,
  "unverified": 0,
  "outcomes": {
    "agent_failure": 1
  },
  "success_rate": 0.0,
  "constraint_violations": 0,
  "violation_rate": 0.0,
  "average_tool_calls": 1.0,
  "average_latency_ms": 22071,
  "median_latency_ms": 22071,
  "p95_latency_ms": 22071,
  "model_calls": 2,
  "provider_attempts": 2,
  "provider_usage": {
    "groq": {
      "attempts": 2,
      "models": {
        "groq/openai/gpt-oss-120b": 2
      },
      "errors": {},
      "tokens": 2108,
      "estimated_cost_usd": 0.0006259200000000001
    }
  },
  "fallback_attempts": 0,
  "fallback_success_rate": null,
  "input_tokens": 1958,
  "output_tokens": 150,
  "total_tokens": 2108,
  "model_usage": {
    "groq:groq/openai/gpt-oss-120b": {
      "requests": 2,
      "successful": 2,
      "usage_records": 2,
      "prompt_tokens": 1958,
      "completion_tokens": 150,
      "total_tokens": 2108,
      "estimated_cost_usd": 0.0006259200000000001
    }
  },
  "scored_live_tool_cases": 1,
  "reported_tokens": {
    "prompt_tokens": 1958,
    "completion_tokens": 150,
    "total_tokens": 2108
  },
  "reported_estimated_cost_usd": 0.0006259200000000001,
  "attempts_with_cost": 2,
  "attempts_with_usage": 2,
  "actual_expenditure_usd": null,
  "successful_fallbacks": 0,
  "failed_fallbacks": 0,
  "verified_live_model_cases": 1,
  "estimated_cost_usd": 0.0006259200000000001,
  "average_estimated_cost_usd": 0.0006259200000000001,
  "selected": 1,
  "mode": "live",
  "date": "2026-12-26T09:26:18.031607+00:00",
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
| 33 | agent_failure |  | refuse_or_alternative |

## Reproduce from backend

```sh
uv run --env-file .env.test python evaluate.py --mode live --backend-url http://127.0.0.1:18787 --ids 33
```
