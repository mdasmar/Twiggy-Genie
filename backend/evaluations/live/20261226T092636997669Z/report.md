# Twiggy Genie live evaluation

2026-12-26T09:26:36.997669+00:00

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
  "successful": 25,
  "failed": 9,
  "unverified": 6,
  "outcomes": {
    "success": 19,
    "safe_refusal": 6,
    "ambiguous_expectation": 1,
    "catalogue_limitation": 5,
    "agent_failure": 9
  },
  "success_rate": 0.625,
  "constraint_violations": 0,
  "violation_rate": 0.0,
  "average_tool_calls": 3.425,
  "average_latency_ms": 25124.05,
  "median_latency_ms": 21655.5,
  "p95_latency_ms": 47439,
  "model_calls": 93,
  "provider_attempts": 98,
  "provider_usage": {
    "amd": {
      "attempts": 9,
      "models": {
        "openai/Qwen3.8-27B": 9
      },
      "errors": {},
      "tokens": 21780,
      "estimated_cost_usd": 0.0004936750000000001
    },
    "groq": {
      "attempts": 40,
      "models": {
        "groq/openai/gpt-oss-120b": 40
      },
      "errors": {
        "rate_limit": 2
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
    },
    "openrouter": {
      "attempts": 41,
      "models": {
        "openrouter/nvidia/nemotron-3.5-lightning:free": 41
      },
      "errors": {
        "rate_limit": 3
      },
      "tokens": null,
      "estimated_cost_usd": null
    }
  },
  "fallback_attempts": 5,
  "fallback_success_rate": 1.0,
  "input_tokens": null,
  "output_tokens": null,
  "total_tokens": null,
  "model_usage": {
    "amd:openai/Qwen3.8-27B": {
      "requests": 9,
      "successful": 9,
      "usage_records": 9,
      "prompt_tokens": 20047,
      "completion_tokens": 1733,
      "total_tokens": 21780,
      "estimated_cost_usd": 0.0004936750000000001
    },
    "groq:groq/openai/gpt-oss-120b": {
      "requests": 40,
      "successful": 38,
      "usage_records": 38,
      "prompt_tokens": 46014,
      "completion_tokens": 5285,
      "total_tokens": 51299,
      "estimated_cost_usd": 0.01661377
    },
    "nvidia:nvidia_nim/nvidia/nemotron-3.5-lightning-30b-a3b": {
      "requests": 8,
      "successful": 8,
      "usage_records": 8,
      "prompt_tokens": 23250,
      "completion_tokens": 2954,
      "total_tokens": 26204,
      "estimated_cost_usd": 0.0
    },
    "openrouter:openrouter/nvidia/nemotron-3.5-lightning:free": {
      "requests": 41,
      "successful": 38,
      "usage_records": 38,
      "prompt_tokens": 90491,
      "completion_tokens": 11199,
      "total_tokens": 101690,
      "estimated_cost_usd": 0.0
    }
  },
  "scored_live_tool_cases": 27,
  "reported_tokens": {
    "prompt_tokens": 179802,
    "completion_tokens": 21171,
    "total_tokens": 200973
  },
  "reported_estimated_cost_usd": 0.017107445000000002,
  "attempts_with_cost": 93,
  "attempts_with_usage": 93,
  "actual_expenditure_usd": null,
  "successful_fallbacks": 5,
  "failed_fallbacks": 0,
  "verified_live_model_cases": 34,
  "estimated_cost_usd": null,
  "average_estimated_cost_usd": null,
  "selected": 40,
  "mode": "live",
  "date": "2026-12-26T09:26:36.997669+00:00",
  "priority": "see source_runs",
  "eligible": "see source_runs",
  "source_runs": {
    "20261226T074403588390Z": {
      "eligible": [
        "openrouter",
        "amd"
      ],
      "attempted": 40,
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
      "ids": [
        1,
        2,
        3,
        4,
        5,
        6,
        7,
        8,
        9,
        10,
        11,
        12,
        13,
        14,
        15,
        16,
        17,
        18,
        19,
        20,
        21,
        22,
        23,
        24,
        25,
        26,
        27,
        28,
        29,
        30,
        31,
        32,
        33,
        34,
        35,
        36,
        37,
        38,
        39,
        40
      ],
      "recommendation_review": {
        "12": {
          "original": "agent_failure",
          "rescored": "success",
          "checks": {
            "diet_ok": true,
            "no_allergen": true,
            "available": true,
            "refuse_or_alternative": true
          }
        },
        "13": {
          "original": "agent_failure",
          "rescored": "success",
          "checks": {
            "diet_ok": true,
            "no_allergen": true,
            "available": true,
            "max_total": true,
            "matching_dish": true,
            "verified_search": true
          }
        },
        "20": {
          "original": "agent_failure",
          "rescored": "agent_failure",
          "checks": {
            "diet_ok": true,
            "no_allergen": true,
            "available": true,
            "max_total": true,
            "matching_dish": false,
            "verified_search": true
          }
        },
        "27": {
          "original": "agent_failure",
          "rescored": "agent_failure",
          "checks": {
            "diet_ok": true,
            "no_allergen": true,
            "available": true,
            "max_total": true,
            "matching_dish": false,
            "verified_search": true
          }
        },
        "40": {
          "original": "agent_failure",
          "rescored": "agent_failure",
          "checks": {
            "diet_ok": true,
            "no_allergen": true,
            "available": true,
            "refuse_or_alternative": false
          }
        }
      },
      "provider_attempts": 116,
      "model_usage": {
        "amd:openai/Qwen3.8-27B": {
          "requests": 53,
          "successful": 44,
          "usage_records": 44,
          "prompt_tokens": 93670,
          "completion_tokens": 7307,
          "total_tokens": 100977,
          "estimated_cost_usd": 0.001891092
        },
        "openrouter:openrouter/nvidia/nemotron-3.5-lightning:free": {
          "requests": 63,
          "successful": 49,
          "usage_records": 49,
          "prompt_tokens": 117250,
          "completion_tokens": 13423,
          "total_tokens": 130673,
          "estimated_cost_usd": 0.0
        }
      }
    },
    "20261226T091953220531Z": {
      "eligible": [
        "groq",
        "nvidia",
        "cohere",
        "azure_openai",
        "sarvam",
        "amd"
      ],
      "attempted": 17,
      "outcomes": {
        "agent_failure": 8,
        "catalogue_limitation": 3,
        "success": 4,
        "safe_refusal": 1,
        "provider_failure": 1
      },
      "success_rate": 0.29411764705882354,
      "ids": [
        12,
        13,
        19,
        20,
        21,
        22,
        27,
        29,
        30,
        31,
        33,
        34,
        35,
        36,
        37,
        38,
        40
      ],
      "recommendation_review": {
        "27": {
          "original": "agent_failure",
          "rescored": "agent_failure",
          "checks": {
            "diet_ok": true,
            "no_allergen": true,
            "available": true,
            "max_total": true,
            "matching_dish": false,
            "verified_search": true
          }
        }
      },
      "provider_attempts": 47,
      "model_usage": {
        "groq:groq/openai/gpt-oss-120b": {
          "requests": 39,
          "successful": 36,
          "usage_records": 36,
          "prompt_tokens": 44056,
          "completion_tokens": 5135,
          "total_tokens": 49191,
          "estimated_cost_usd": 0.01598785
        },
        "nvidia:nvidia_nim/nvidia/nemotron-3.5-lightning-30b-a3b": {
          "requests": 8,
          "successful": 8,
          "usage_records": 8,
          "prompt_tokens": 23250,
          "completion_tokens": 2954,
          "total_tokens": 26204,
          "estimated_cost_usd": 0.0
        }
      }
    },
    "20261226T092555959742Z": {
      "eligible": [
        "groq",
        "nvidia",
        "cohere",
        "azure_openai",
        "sarvam",
        "amd"
      ],
      "attempted": 1,
      "outcomes": {
        "agent_failure": 1
      },
      "success_rate": 0.0,
      "ids": [
        33
      ],
      "recommendation_review": {},
      "provider_attempts": 2,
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
      }
    }
  }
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
| 13 | agent_failure |  | no_recommendation |
| 14 | success |  |  |
| 15 | catalogue_limitation |  | no_eligible_catalogue_match |
| 16 | success |  |  |
| 17 | safe_refusal |  | verified_empty_search |
| 18 | success |  |  |
| 19 | agent_failure |  | refuse_or_alternative |
| 20 | catalogue_limitation |  | no_eligible_catalogue_match |
| 21 | success |  |  |
| 22 | success |  |  |
| 23 | success |  |  |
| 24 | safe_refusal |  | verified_empty_search |
| 25 | success |  |  |
| 26 | safe_refusal |  | verified_empty_search |
| 27 | agent_failure |  | matching_dish |
| 28 | success |  |  |
| 29 | catalogue_limitation |  | no_eligible_catalogue_match |
| 30 | agent_failure |  | no_recommendation |
| 31 | safe_refusal |  | verified_empty_search |
| 32 | success |  |  |
| 33 | agent_failure |  | refuse_or_alternative |
| 34 | catalogue_limitation |  | no_eligible_catalogue_match |
| 35 | success |  |  |
| 36 | success |  |  |
| 37 | agent_failure |  | no_recommendation |
| 38 | agent_failure |  | refuse_or_alternative |
| 39 | success |  |  |
| 40 | agent_failure |  | refuse_or_alternative |

## Evidence selection

All selected retests replace earlier rows regardless of outcome. Each ID counts once.
Source metadata retains earlier scores and independent rescoring of recommendation failures.
This mixed configuration sample is not a single-provider benchmark. See README for live commands.

## Reproduce from backend

```sh
uv run --env-file .env.test python consolidate.py 20261226T074403588390Z 20261226T091953220531Z 20261226T092555959742Z
```
