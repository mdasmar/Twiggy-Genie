"""Aggregate allowlisted metrics. Unknown usage never becomes a guessed cost."""

import json
import math
import statistics
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

from app import providers


def rate(n, d):
    return n / d if d else None


def known_sum(values):
    return sum(values) if values and all(v is not None for v in values) else None


def measurements(turns):
    metrics = [turn["metrics"] for turn in turns]
    attempts = [a for m in metrics for a in m["provider_attempts"]]
    tools = [t["name"] for m in metrics for t in m["tools"]]
    result = {"model_calls": sum(m["model_calls"] for m in metrics),
              "tool_calls": len(tools), "tools": tools, "attempts": attempts}
    for field in ("prompt_tokens", "completion_tokens", "total_tokens", "estimated_cost_usd"):
        result[field] = known_sum([a.get(field) for a in attempts])
    return result


def reported_usage(attempts):
    usage = {}
    for key in ("prompt_tokens", "completion_tokens", "total_tokens", "estimated_cost_usd"):
        values = [a[key] for a in attempts if a.get(key) is not None]
        usage[key] = sum(values) if values else None
    return usage


def live_tool_case(row):
    if row["outcome"] not in {"success", "safe_refusal", "agent_failure"}:
        return False
    return any(a["provider"] != "mock" and a["outcome"] == "success" for a in row["attempts"]) and any(
        t.get("outcome") == "success" for turn in row.get("turns", []) for t in turn["metrics"]["tools"]
    )


def summarize(rows):
    count = len(rows)
    outcomes = Counter(r["outcome"] for r in rows)
    success = outcomes["success"] + outcomes["safe_refusal"]
    failed = outcomes["agent_failure"]
    times = sorted(r["latency_ms"] for r in rows)
    violations = sum(len(r["violations"]) for r in rows)
    attempts = [a for row in rows for a in row["attempts"]]
    by_provider = {}
    for name in sorted({a["provider"] for a in attempts}):
        group = [a for a in attempts if a["provider"] == name]
        by_provider[name] = {
            "attempts": len(group), "models": dict(Counter(a["model"] for a in group)),
            "errors": dict(Counter(a["outcome"] for a in group if a["outcome"] != "success")),
            "tokens": known_sum([a.get("total_tokens") for a in group]),
            "estimated_cost_usd": known_sum([a.get("estimated_cost_usd") for a in group]),
        }
    by_model = {}
    for provider, detail in by_provider.items():
        for model in detail["models"]:
            group = [a for a in attempts if a["provider"] == provider and a["model"] == model]
            by_model[f"{provider}:{model}"] = {
                "requests": len(group),
                "successful": sum(a["outcome"] == "success" for a in group),
                "usage_records": sum(a.get("total_tokens") is not None for a in group),
                **reported_usage(group),
            }
    fallback = [a for a in attempts if a.get("fallback")]
    cost = known_sum([a.get("estimated_cost_usd") for a in attempts])
    return {
        "official_cases": 40, "unique_requests": len({r["text"] for r in rows}),
        "attempted": count, "completed": success + failed, "successful": success,
        "failed": failed, "unverified": count - success - failed, "outcomes": dict(outcomes),
        "success_rate": rate(success, count), "constraint_violations": violations,
        "violation_rate": rate(sum(bool(r["violations"]) for r in rows), count),
        "average_tool_calls": rate(sum(r["tool_calls"] for r in rows), count),
        "average_latency_ms": statistics.mean(times), "median_latency_ms": statistics.median(times),
        "p95_latency_ms": times[math.ceil(.95 * count) - 1],
        "model_calls": sum(r["model_calls"] for r in rows), "provider_attempts": len(attempts),
        "provider_usage": by_provider, "fallback_attempts": len(fallback),
        "fallback_success_rate": rate(sum(a["outcome"] == "success" for a in fallback), len(fallback)),
        "input_tokens": known_sum([a.get("prompt_tokens") for a in attempts]),
        "output_tokens": known_sum([a.get("completion_tokens") for a in attempts]),
        "total_tokens": known_sum([a.get("total_tokens") for a in attempts]),
        "model_usage": by_model,
        "scored_live_tool_cases": sum(live_tool_case(row) for row in rows),
        "reported_tokens": {k: v for k, v in reported_usage(attempts).items() if k.endswith("_tokens")},
        "reported_estimated_cost_usd": reported_usage(attempts)["estimated_cost_usd"],
        "attempts_with_cost": sum(a.get("estimated_cost_usd") is not None for a in attempts),
        "attempts_with_usage": sum(a.get("total_tokens") is not None for a in attempts),
        "actual_expenditure_usd": None,
        "successful_fallbacks": sum(a["outcome"] == "success" for a in fallback),
        "failed_fallbacks": sum(a["outcome"] != "success" for a in fallback),
        "verified_live_model_cases": sum(any(a["provider"] != "mock" and a["outcome"] == "success"
                                           for a in row["attempts"]) for row in rows),
        "estimated_cost_usd": cost, "average_estimated_cost_usd": cost / count if cost is not None else None,
    }


def write_reports(args, rows, folder=None, selected=None, *, sources=None):
    now = datetime.now(UTC)
    folder = folder or Path("evaluations") / args.mode / now.strftime("%Y%m%dT%H%M%S%fZ")
    folder.mkdir(parents=True, exist_ok=True)
    for row in rows:
        row.update(measurements(row["turns"]))
        row["mode"] = args.mode
        if args.mode == "mock":
            for attempt in row["attempts"]:
                attempt["model"] = "deterministic-mock"
    summary = summarize(rows)
    priority = providers.priority()
    summary.update(selected=selected or len(rows), mode=args.mode, date=now.isoformat(), priority=priority,
                   eligible=["mock"] if args.mode == "mock" else [p for p, _ in providers.candidates()])
    if sources:
        summary["source_runs"] = sources
        summary["priority"] = summary["eligible"] = "see source_runs"
    selection = " --ids " + " ".join(str(row["id"]) for row in rows) if len(rows) < 40 else ""
    single = " --provider " + args.provider if args.provider else ""
    command = f"uv run --env-file .env.test python evaluate.py --mode {args.mode} --backend-url {args.backend_url}{single}{selection}"
    if sources:
        command = "uv run --env-file .env.test python consolidate.py " + " ".join(sources)
    (folder / "results.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    blob = json.dumps(summary, indent=2)
    (folder / "summary.json").write_text(blob + "\n")
    lines = [
        f"# Twiggy Genie {args.mode} evaluation", "", now.isoformat(), "",
        "Mock runs use a simulated model and real isolated commerce. Only live runs measure model performance.",
        "Fresh users receive original profiles. Missing budgets use the API maximum to avoid imposing a lower cap.",
        "The first returned choice is used for requested checkout. Only displayed stages receive distinct approvals.",
        "Catalogue IDs, recorded allergens, city, availability, spice, strict prices and city-reference ETA are checked.",
        "Desserts use restaurant cuisine. Allergen alternatives must retain the requested dish family. Subjective qualities such as lightness are not scored.",
        "Unexercised injection and contradictory budget cases receive no success credit.",
        "Completed means scored success, verified safe refusal or agent failure. Other outcomes are unverified.",
        "Success includes verified safe refusals. Success and cases with observed violations divide by attempted cases.",
        "Means use all attempts. Latency includes account setup, turns, checks and cleanup. P95 uses nearest rank.",
        "Fallback rate divides successful secondary attempts by secondary attempts. Null means missing data or no denominator.",
        "Reported tokens sum known values only. Totals require every provider attempt to report usage.",
        "Verified live model cases count requests with at least one successful live completion. Rule-only cases are separate.",
        "Scored live tool cases require a scored outcome, a successful live completion and a successful MCP call.",
        "Per-model sums and reported cost cover known attempts only. Credits and actual charges are unverified.",
        "Costs are token-equivalent estimates, never billed expenditure. Missing attempt data makes totals unknown.",
        "", "## Results", "", "```json", blob, "```", "", "## Case analysis", "",
        "| ID | Outcome | Violations | Reason |", "|---|---|---|---|",
    ]
    for r in rows:
        lines.append(f"| {r['id']} | {r['outcome']} | {', '.join(r['violations'])} | {r.get('reason', '')} |")
    if sources:
        lines.extend(["", "## Evidence selection", "",
                      "All selected retests replace earlier rows regardless of outcome. Each ID counts once.",
                      "Source metadata retains earlier scores and independent rescoring of recommendation failures.",
                      "This mixed configuration sample is not a single-provider benchmark. See README for live commands."])
    lines.extend(["", "## Reproduce from backend", "", "```sh", command, "```", ""])
    (folder / "report.md").write_text("\n".join(lines))
    return folder
