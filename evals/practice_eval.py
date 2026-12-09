"""Run the fixed practice-planner dataset against the actual FastAPI route."""

import argparse
from contextlib import ExitStack
import json
import os
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from practice import GoalMatch, Schedule, WebDrills

DATASET = Path(__file__).with_name("practice_cases.json")


def run_case(app, client, case, live_classifier):
    calls = {"search": 0, "classify": 0}
    real_classify = app.classify_practice_goal

    async def classify(prompt):
        calls["classify"] += 1
        if live_classifier and case.get("live_classifier"):
            return await real_classify(prompt)
        assert "classifier_fixture" in case, "Unexpected classifier call"
        return GoalMatch.model_validate(case["classifier_fixture"])

    async def propose(*args, **kwargs):
        assert "planner_fixture" in case, "Unexpected planner call"
        return Schedule.model_validate({"blocks": case["planner_fixture"]})

    async def search(*args, **kwargs):
        calls["search"] += 1
        assert "search_fixture" in case, "Unexpected web search"
        return case["search_fixture"]

    async def extract(*args, **kwargs):
        assert "extraction_fixture" in case, "Unexpected web extraction"
        return WebDrills.model_validate(case["extraction_fixture"])

    with ExitStack() as mocks:
        for name, replacement in {
            "classify_practice_goal": classify,
            "propose_practice": propose,
            "search_available": lambda: True,
            "search_web": search,
            "extract_web_drills": extract,
        }.items():
            mocks.enter_context(patch.object(app, name, replacement))
        route = case.get("route", "/practice-plan")
        response = client.post(route, json=case["request"])
        body = response.json()
        result = body.get("research", {}).get("practice", {}) if route == "/chat" else body
        if "followup" in case and body.get("session_id"):
            followup = client.post(route, json={
                "message": case["followup"]["message"], "session_id": body["session_id"],
            })
            result["followup"] = followup.json().get("research", {}).get("practice", {})
        if "approve_followup" in case and result.get("approval_token"):
            approved = client.post(route, json={
                **case["request"], "replacement_approval": result["approval_token"],
            })
            result["approved_followup"] = approved.json()
    return response.status_code, result, calls


def check_case(case, http_status, response, calls):
    expected = case["expect"]
    request = case["request"]
    blocks = response.get("blocks", [])
    review = response.get("review_candidates", [])
    urls = {row["source"]["url"] for row in blocks + review if row.get("source")}
    conflicts = " ".join(response.get("rejected_conflicts", []) + response.get("unresolved_conflicts", []))
    checks = {
        "http": http_status == 200,
        "status": response.get("status") == expected["status"],
        "searches": calls["search"] == expected["searches"],
    }
    if response.get("status") == "checked":
        checks["checked_has_blocks"] = bool(blocks)
        checks["checked_fits"] = (
            all(
                1 <= row["players"] <= request["players"]
                and (row["court"] == "half" or request["court"] == "full")
                and row["minutes"] > 0
                for row in blocks
            )
            and sum(row["minutes"] for row in blocks) == response.get("used_minutes")
            and response["used_minutes"] <= request["minutes"]
        )
    if "goal" in expected:
        checks["goal"] = bool(blocks) and all(row.get("goal") == expected["goal"] for row in blocks)
    if "exact_blocks" in expected:
        checks["exact_blocks"] = [
            {"drill_id": row.get("drill_id"), "minutes": row["minutes"]} for row in blocks
        ] == expected["exact_blocks"]
    if "missing_resources" in expected:
        checks["missing_resources"] = sorted(response.get("missing_resources", [])) == sorted(expected["missing_resources"])
    if "classifications" in expected:
        checks["classifications"] = calls["classify"] == expected["classifications"]
    if "followup" in case:
        followup = response.get("followup", {})
        checks["only_missing_resources"] = (
            followup.get("status") == "confirm_resources"
            and followup.get("missing_resources") == case["followup"]["missing_resources"]
        )
    if "approve_followup" in case:
        approved = response.get("approved_followup", {})
        checks["approved_replacement"] = (
            approved.get("status") == "checked" and approved.get("source") == "revised_saved"
            and [{"drill_id": row.get("drill_id"), "minutes": row.get("minutes")}
                 for row in approved.get("blocks", [])] == case["approve_followup"]
        )
    if "source" in expected:
        checks["source"] = response.get("source") == expected["source"]
    if "conflicts" in expected:
        checks["conflicts"] = all(term in conflicts for term in expected["conflicts"])
    if "excluded_drills" in expected:
        checks["excluded_drills"] = all(row.get("drill_id") not in expected["excluded_drills"] for row in blocks)
    if "source_url" in expected:
        checks["source_url"] = bool(urls) and urls == {expected["source_url"]}
    if "used_minutes" in expected:
        checks["used_minutes"] = response.get("used_minutes") == expected["used_minutes"]
    if expected.get("no_checked_plan"):
        checks["no_checked_plan"] = response.get("status") != "checked" and not blocks
    if expected.get("has_review_candidates"):
        checks["has_review_candidates"] = bool(review) and all(
            row.get("source_idea") and row.get("setup")
            and 1 <= row["players"] <= request["players"]
            and (row["court"] == "half" or request["court"] == "full")
            and 1 <= row["minutes"] <= request["minutes"]
            for row in review
        )
    if expected.get("asks_question"):
        checks["asks_question"] = response.get("message", "").strip().endswith(("?", "？"))
    if expected.get("no_sources"):
        checks["no_sources"] = not urls
    if "web_notice_contains" in expected:
        checks["web_notice_contains"] = expected["web_notice_contains"] in response.get("web_notice", "")
    return [name for name, passed in checks.items() if not passed]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live-classifier", action="store_true", help="Use the real model for flagged intent cases; web and drafts remain fixtures.")
    parser.add_argument("--strict", action="store_true", help="Exit nonzero for any unmet expectation, including documented gaps.")
    options = parser.parse_args()
    os.environ["LITELLM_LOCAL_MODEL_COST_MAP"] = "True"
    import app
    cases = json.loads(DATASET.read_text(encoding="utf-8"))
    counts = {"PASS": 0, "FAIL": 0, "KNOWN GAP": 0}
    print("Mode:", "real classifier for flagged cases" if options.live_classifier else "fixed fixtures, no external calls")
    with TestClient(app.app) as client:
        for case in cases:
            http, response, calls = run_case(app, client, case, options.live_classifier)
            failures = check_case(case, http, response, calls)
            gap = case.get("known_gap", {})
            is_known_gap = failures and set(failures) <= set(gap.get("checks", []))
            label = "KNOWN GAP" if is_known_gap else "FAIL" if failures else "PASS"
            counts[label] += 1
            print(f"{label:9} {case['id']}")
            if failures:
                print(f"          {', '.join(failures)} (HTTP {http}, status {response.get('status', 'missing')})")
            if is_known_gap:
                print(f"          {gap['reason']}")
    print(f"{counts['PASS']}/{len(cases)} passed, {counts['KNOWN GAP']} known gaps, {counts['FAIL']} unexpected failures.")
    return int(bool(counts["FAIL"] or (options.strict and counts["KNOWN GAP"])))


if __name__ == "__main__":
    raise SystemExit(main())
