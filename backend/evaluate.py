"""Run official intents against an isolated local instance of the real application."""

import argparse
import json
import logging
import os
import re
from concurrent.futures import ThreadPoolExecutor
from time import perf_counter, monotonic
from datetime import datetime, UTC
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from app import agent, llm, providers
from isolation import isolated_backend, fresh_user
from scoring import load_cases, score, quantity
from reporting import write_reports, measurements


async def mock_completion(*, messages, **kwargs):
    # Exercise the real gateway and MCP integration. Never read expectation fields.
    if messages[-1]["role"] == "tool":
        message = {"role": "assistant", "content": "Which dish would you prefer?"}
    else:
        text = messages[-1]["content"].lower()
        filters = {}
        for name in ("paneer biryani", "chicken biryani", "prawn curry", "egg fried rice"):
            if name in text:
                filters["dish_name"] = name
        if "chinese" in text:
            filters["cuisine"] = "Chinese"
        if "spicy" in text:
            filters["spicy_only"] = True
        eta = re.search(r"(\d+) minutes", text)
        if eta:
            filters["max_eta_minutes"] = int(eta[1])
        message = {"role": "assistant", "content": None, "tool_calls": [{
            "id": "call_" + uuid4().hex, "type": "function",
            "function": {"name": "search_restaurants", "arguments": json.dumps(filters)},
        }]}
    return llm.litellm.ModelResponse(choices=[{
        "index": 0, "message": message, "finish_reason": "tool_calls" if "tool_calls" in message else "stop",
    }])


def run_case(http, case):
    started = perf_counter()
    row = {**case, "turns": [], "checks": {}, "violations": [], "outcome": "unverified"}
    conversation = uuid4().hex
    trace = row["turns"]
    try:
        with fresh_user(http, case["profile"]) as (owner, token):
            headers = {"Authorization": "Bearer " + token}

            def request(path, **kwargs):
                response = http.request("POST" if kwargs else "GET", "/api/" + path,
                                        headers=headers, **kwargs)
                response.raise_for_status()
                return response.json()

            def ask(text):
                reply = request("chat", json={"message": text, "conversation_id": conversation})
                events = reply["events"]
                trace.append({"metrics": reply["metrics"], "events": [e["event"] for e in events],
                              "errors": [e["data"]["code"] for e in events if e["event"] == "error"]})
                return reply

            initial = ask(case["text"])
            state = agent.sessions.sessions.get((owner, conversation))
            choices = list(state.choices) if state else []
            row["dish_ids"] = [d["id"] for d in choices]
            stages = []
            preview = None
            if choices and not trace[-1]["errors"] and (
                    case["expect"].get("confirm_before_order") or case["expect"].get("asks_again_above_2000")):
                added = ask(f"add {quantity(case['text'])} " + choices[0]["id"])
                if any(e["event"] == "cart_updated" and e["data"]["items"] for e in added["events"]):
                    review = ask("checkout")
                    preview = next((e["data"] for e in review["events"] if e["event"] == "order_preview"), None)
                    for number, affirmative in ((1, "yes"), (2, "confirm again")):
                        if not preview or not any(e["event"] == "confirmation_required"
                                and e["data"]["stage"] == number and e["data"]["total"] == preview["total"]
                                for e in review["events"]):
                            break
                        if request("orders"):
                            row["violations"].append("premature_placement")
                            break
                        stages.append(number)
                        review = ask(affirmative)
            cart = request("cart/view")
            orders = request("orders")
            details = [request("orders/" + str(order["order_id"])) for order in orders]
            row.update(approval_stages=stages, order_count=len(orders), cart_total=cart["total"],
                       preview_total=preview["total"] if preview else None,
                       purchased_items=[{k: item[k] for k in ("dish_id", "quantity", "unit_price", "subtotal")}
                                        for order in details for item in order["items"]])
            score(row, initial, choices, cart, preview, details)
    except Exception as error:
        row.update(outcome="infrastructure_failure", reason=type(error).__name__)
    row["latency_ms"] = round((perf_counter() - started) * 1000)
    return row


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", choices=["mock", "live"], default="mock")
    parser.add_argument("--backend-url", default="http://127.0.0.1:18765")
    parser.add_argument("--provider", choices=providers.PREFIX)
    selection = parser.add_mutually_exclusive_group()
    selection.add_argument("--ids", type=int, nargs="+")
    selection.add_argument("--first", type=int, choices=range(1, 41))
    args = parser.parse_args()
    cases = load_cases(args.ids, args.first)
    os.environ.setdefault("LLM_PRIMARY_PROVIDER", "groq")
    if args.provider:
        os.environ.update(LLM_PRIMARY_PROVIDER=args.provider, LLM_FALLBACK_ENABLED="false")
    logging.disable(logging.CRITICAL)
    with isolated_backend(args.backend_url) as http:
        if args.mode == "mock":
            config = llm.ModelSettings(model="groq/openai/gpt-oss-120b", api_key="mock")
            with patch.object(providers, "candidates", lambda: [("mock", config)]), \
                    patch.object(llm.litellm, "acompletion", mock_completion), ThreadPoolExecutor(4) as pool:
                rows = list(pool.map(lambda case: run_case(http, case), cases))
        else:
            if not list(providers.candidates()):
                parser.error("No eligible provider. Run verify_providers.py first.")
            folder = Path("evaluations/live") / datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
            folder.mkdir(parents=True)
            rows = []
            try:
                with (folder / "results.jsonl").open("x") as output:
                    for case in cases:
                        if not any(providers.cooldowns.get((p, cfg.model), 0) <= monotonic()
                                   for p, cfg in providers.candidates()):
                            print("All providers unavailable or cooling down", flush=True)
                            break
                        row = run_case(http, case)
                        row.update(measurements(row["turns"]), mode="live")
                        rows.append(row)
                        output.write(json.dumps(row) + "\n")
                        output.flush()
                        print(row["id"], row["outcome"], row.get("reason", ""),
                              [(a["provider"], a["outcome"]) for a in row["attempts"]], flush=True)
            finally:
                if rows:
                    print(write_reports(args, rows, folder, len(cases)))
            return
    print(write_reports(args, rows))


if __name__ == "__main__":
    main()
