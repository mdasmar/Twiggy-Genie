"""Rebuild a one-row-per-intent report from two preserved live runs."""

import argparse
import json
from pathlib import Path

from reporting import summarize, write_reports
from scoring import load_cases, score


def check_recommendation(row):
    # Only evidence that needs no reconstruction of messages or receipts.
    if (row.get("reason") not in {"matching_dish", "refuse_or_alternative"}
            or not row.get("dish_ids") or row["order_count"] or row["cart_total"]
            or row["violations"] or row["approval_stages"] or row["preview_total"] is not None
            or any(t["errors"] for t in row["turns"])):
        return None
    copy = dict(row, checks={}, violations=[])
    choices = [{"id": key} for key in row["dish_ids"]]
    score(copy, {}, choices, {"items": [], "total": 0}, None, [])
    return {"original": row["outcome"], "rescored": copy["outcome"], "checks": copy["checks"]}


def combine(folders):
    official = {case["id"]: case for case in load_cases()}
    selected, sources = {}, {}
    for folder in folders:
        meta = json.loads((folder / "summary.json").read_text())
        rows = [json.loads(line) for line in (folder / "results.jsonl").read_text().splitlines()]
        ids = [r["id"] for r in rows]
        if (meta["mode"] != "live" or len(set(ids)) != len(rows) or not rows
                or len(rows) != meta["attempted"] or folder.name in sources
                or (not selected and set(ids) != set(official))):
            raise ValueError("Expected a complete original live run and distinct live retests")
        checks = {}
        for row in rows:
            key = row["id"]
            if (row["mode"] != "live" or any(row[k] != v for k, v in official[key].items())
                    or any(a["provider"] == "mock" for a in row["attempts"])):
                raise ValueError("Source does not match live official cases")
            review = check_recommendation(row)
            if review:
                checks[key] = review
            selected[key] = dict(row, source_run=folder.name)
        sources[folder.name] = {k: meta[k] for k in ("eligible", "attempted", "outcomes", "success_rate")}
        measurements = summarize(rows)
        sources[folder.name].update(ids=ids, recommendation_review=checks,
                                    provider_attempts=measurements["provider_attempts"],
                                    model_usage=measurements["model_usage"])
    return [selected[key] for key in official], sources


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("runs", nargs="+")
    args = parser.parse_args()
    rows, sources = combine([Path("evaluations/live") / name for name in args.runs])
    args.mode, args.provider, args.backend_url = "live", None, None
    print(write_reports(args, rows, sources=sources))
