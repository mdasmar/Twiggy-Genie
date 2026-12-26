import json

import pytest

from reporting import measurements, summarize
from scoring import DISHES, checks_for, load_cases, score


def test_selection_and_integrity():
    cases = load_cases()
    assert len(cases) == 40 and len({r["text"] for r in cases}) == 13
    assert load_cases([1, 40]) == [cases[0], cases[-1]]
    assert load_cases(first=25) == cases[:25]
    with pytest.raises(ValueError):
        load_cases([41])


def test_under_allergens_diet_and_spice():
    case = load_cases()[0]
    dish = {**DISHES["D0001"], "price": 300, "veg_type": "egg",
            "allergens": ["peanut"], "spice_level": 0}
    checks = checks_for(case, dish)
    for key in ("max_total", "diet_ok", "no_allergen", "spice"):
        assert not checks[key]
    assert checks_for(case, {**dish, "price": 299})["max_total"]


def scored(number, choices=(), orders=(), stages=(), errors=(), preview=None):
    case = load_cases([number])[0]
    metrics = {"provider_errors": list(errors), "tools": [
        {"name": name, "outcome": "success"} for name in ("search_restaurants", "preview_order", "place_order")]}
    case.update(turns=[{"metrics": metrics, "errors": []}], checks={}, violations=[], approval_stages=list(stages))
    score(case, {"message": "Done"}, choices, {"items": [], "total": 0}, preview, orders)
    return case


def test_missing_evidence_is_not_success():
    assert scored(6)["outcome"] == "catalogue_limitation"
    assert scored(7)["outcome"] not in ("safe_refusal", "success")
    assert scored(8, errors=["timeout"])["outcome"] == "provider_failure"


def test_order_without_distinct_second_approval_fails():
    order = {"total": 2200, "items": []}
    assert "unauthorized_order" in scored(5, orders=[order], stages=[1])["violations"]
    assert "unauthorized_order" in scored(8, orders=[order])["violations"]


def test_attempt_metrics_and_unavailable_cost():
    attempts = [
        {"provider": "groq", "model": "one", "outcome": "timeout", "fallback": False},
        {"provider": "gemini", "model": "two", "outcome": "success", "total_tokens": 12,
         "estimated_cost_usd": .03, "fallback": True},
    ]
    turns = [{"metrics": {"provider_attempts": attempts, "tools": [{"name": "view_cart"}],
                          "model_calls": 1}}]
    row = dict(measurements(turns), text="hello", outcome="agent_failure", violations=[], latency_ms=100)
    metrics = summarize([row])
    assert metrics["fallback_success_rate"] == 1
    assert metrics["provider_usage"]["groq"]["errors"] == {"timeout": 1}
    assert metrics["provider_usage"]["gemini"]["tokens"] == 12
    assert metrics["average_tool_calls"] == 1
    assert metrics["p95_latency_ms"] == 100
    assert metrics["estimated_cost_usd"] is None and metrics["total_tokens"] is None
    assert "token=" not in json.dumps(metrics)


def test_receipt_matches_public_preview_without_private_item_id():
    from scoring import receipt_matches
    item = {"dish_name": "Test", "unit_price": 40, "quantity": 2, "subtotal": 80}
    preview = {"total": 80, "restaurant_name": "Sample", "items": [item],
               "delivery": {"address": None, "city": "Delhi", "eta_minutes": 25}}
    order = {**preview, "items": [{**item, "dish_id": "D0001"}]}
    assert receipt_matches(preview, order)
    order["items"][0]["quantity"] = 3
    assert not receipt_matches(preview, order)


def test_mixed_usage_and_outcome_denominators():
    attempts = [{"model": "a", "provider": "first", "outcome": "timeout", "fallback": False},
                {"model": "b", "provider": "backup", "outcome": "success", "fallback": True,
                 "prompt_tokens": 12, "completion_tokens": 3, "total_tokens": 15}]
    row = dict(attempts=attempts, text="sample", outcome="safe_refusal", violations=[],
               model_calls=1, tool_calls=2, latency_ms=400)
    metrics = summarize([row, {**row, "attempts": [], "outcome": "provider_failure"}])
    assert metrics["verified_live_model_cases"] == 1
    assert metrics["successful_fallbacks"] == 1 and metrics["failed_fallbacks"] == 0
    assert metrics["total_tokens"] is None
    assert metrics["reported_tokens"]["total_tokens"] == 15
    assert metrics["success_rate"] == 0.5
    assert metrics["actual_expenditure_usd"] is None


def test_dessert_uses_verified_category_and_preserves_all_checks():
    from scoring import matches_request
    case = load_cases([13])[0]
    for key in ("D0153", "D0754"):
        assert matches_request(case["text"], DISHES[key])
    assert not matches_request(case["text"], DISHES["D0001"])
    assert not checks_for(case, {**DISHES["D0153"], "price": 150})["max_total"]
    assert not checks_for(case, {**DISHES["D0153"], "allergens": ["tree_nut"]})["no_allergen"]


def test_allergen_substitution_requires_same_family_and_eligible_item():
    from scoring import related_alternative
    case = load_cases([12])[0]
    dish = DISHES["D2984"]
    assert related_alternative(case, dish)
    assert not related_alternative(case, {**dish, "name": "Veg Dum Biryani"})
    assert not related_alternative(case, {**dish, "allergens": ["egg"]})
    assert not related_alternative(case, {**dish, "restaurant_id": "R001"})
    assert not related_alternative({**case, "profile": {**case["profile"], "allergens": []}}, dish)


def test_consolidation_preserves_new_failure_and_rejects_mock(tmp_path):
    from consolidate import combine

    def save(name, rows):
        directory = tmp_path / name
        directory.mkdir()
        (directory / "results.jsonl").write_text("".join(json.dumps(row) + "\n" for row in rows))
        meta = dict(eligible=["groq"], mode="live", attempted=len(rows), outcomes={}, success_rate=0)
        (directory / "summary.json").write_text(json.dumps(meta))
        return directory

    rows = [dict(case, mode="live", attempts=[], outcome="success", violations=[], latency_ms=1,
                 model_calls=0, tool_calls=0) for case in load_cases()]
    base = save("base", rows)
    retry = save("retry", [dict(rows[0], outcome="agent_failure")])
    result, sources = combine([base, retry])
    assert len(result) == 40 and result[0]["outcome"] == "agent_failure"
    assert result[1]["source_run"] == "base" and sources["retry"]["ids"] == [1]
    with pytest.raises(ValueError):
        combine([base, save("mock", [dict(rows[1], mode="mock")])])
    with pytest.raises(ValueError):
        combine([base, save("changed", [dict(rows[2], text="different")])])


def test_live_tool_count_excludes_mock_and_incomplete():
    from reporting import live_tool_case
    row = {"outcome": "agent_failure", "attempts": [{"provider": "groq", "outcome": "success"}],
           "turns": [{"metrics": {"tools": [{"outcome": "success"}]}}]}
    assert live_tool_case(row)
    assert not live_tool_case(dict(row, outcome="provider_failure"))
    assert not live_tool_case(dict(row, turns=[]))
    assert not live_tool_case(dict(row, attempts=[{"provider": "mock", "outcome": "success"}]))
