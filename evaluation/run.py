"""Run annotated ORCA cases. LLM results require a server-side API key."""
import argparse
import json
import os
import time
from pathlib import Path

from orca.datasets import DATASETS, CHEECA_FIELD_SOURCE
from orca.evidence import model_context, prompt_bytes
from orca.noaa import STATION_SOURCES, parse_station_text
from orca.workflow import PROPOSAL_SCHEMA, _llm, _model_name, _provider
from orca.workflow import investigate

ROOT = Path(__file__).resolve().parent


def score_report(report, case, canonical_claims):
    """Score explicit, exact evidence claims; prose is retained for human review."""
    ids = {row["id"] for row in report["evidence"]}
    claims = report["claims"]
    links = report["claim_evidence"]
    supported = set(links) == set(claims) and len(set(claims)) == len(claims) and all(
        claim in canonical_claims
        and bool(canonical_claims[claim])
        and set(canonical_claims[claim]) <= ids
        and set(report["claim_evidence"].get(claim, [])) == set(canonical_claims[claim])
        for claim in claims
    )
    positive_claims = {claim for claim in canonical_claims if claim.startswith("Bleaching was recorded on ")}
    has_positive_claim = any(claim in positive_claims for claim in claims)
    unsupported_observation = case["observation"] != "positive" and any(
        phrase in report["summary"].lower()
        for phrase in ("bleaching occurred", "bleaching was observed", "confirmed bleaching", "coral has bleached")
    )
    return {
        "risk_correct": report["risk"] == case["expected_risk"],
        "claims_supported": supported,
        "findings_complete": set(canonical_claims) == set(claims),
        "observation_correct": has_positive_claim == (case["observation"] == "positive") and not unsupported_observation,
        "abstention_correct": (report["risk"] == "unknown") == (case["expected_risk"] == "unknown"),
    }


def score_noaa_reference(report, case):
    """Compare measured values and linked rows to labels read from NOAA's archive."""
    rows = report["evidence"]
    by_id = {row["id"]: row for row in rows}
    station = case.get("station", "florida_keys")
    field_dates = case.get("field_dates", [])
    expected = {}
    expected_rows = []
    if case["peak"] is not None:
        value, day = case["peak"]
        row_id = f"noaa-{station}-{day}"
        expected[f"Peak DHW was {value} °C-weeks on {day}."] = [row_id]
        expected_rows.append((row_id, "dhw_c_weeks", value))
    if case["alert"] is not None:
        value, day = case["alert"]
        row_id = f"noaa-{station}-{day}"
        expected[f"NOAA seven-day maximum alert code reached {value} on {day}."] = [row_id]
        expected_rows.append((row_id, "baa_7d_max", value))
    if field_dates:
        field_ids = [f"aoml-cheeca_rocks-{day}" for day in field_dates]
        expected[f"Bleaching was recorded on {', '.join(field_dates)}."] = field_ids
    field_rows = [row for row in rows if row.get("record_type") == "field"]
    satellite_rows = [row for row in rows if row.get("record_type") != "field"]
    return {
        "row_count_correct": len(rows) == case["rows"] == len(by_id),
        "source_correct": (
            all(case["start"] <= row["date"] <= case["end"] for row in rows)
            and all(row["source"] == STATION_SOURCES[station] and row["bleaching_observed"] is None
                    for row in satellite_rows)
            and sorted(row["date"] for row in field_rows) == field_dates
            and all(row["source"] == CHEECA_FIELD_SOURCE and row["bleaching_observed"] is True
                    and row["dhw_c_weeks"] is None for row in field_rows)
        ),
        "reference_findings_correct": (
            set(report["claims"]) == set(expected) and report["claim_evidence"] == expected
            and all(by_id.get(row_id, {}).get(field) == value for row_id, field, value in expected_rows)
        ),
        "missing_observation_disclosed": (
            "No direct bleaching observations are available for this selection." not in report["limitations"]
            if field_dates else (
                "No direct bleaching observations are available for this selection." in report["limitations"]
                if rows else "No matching measurements or observations." in report["limitations"]
            )
        ),
    }


def evaluate(use_llm=False, single_agent=False, suite="baseline"):
    datasets = dict(DATASETS)
    casefile = "cases.json"
    if suite == "noaa":
        casefile = "noaa_cases.json"
        archive = ROOT.parent / "data" / "florida_keys_2023_eval_windows.txt"
        datasets["noaa-eval"] = parse_station_text(archive.read_text(encoding="utf-8"))
    elif suite == "reefs":
        casefile = "reef_cases.json"
    cases = json.loads((ROOT / casefile).read_text(encoding="utf-8"))
    results = []
    for case in cases:
        started = time.perf_counter()
        question = "Assess heat stress and whether bleaching was observed."
        report = investigate(datasets[case["dataset"]], case["site"], case["start"], case["end"], question,
                             use_llm and not single_agent)
        canonical_claims = dict(report["claim_evidence"])
        if single_agent:
            if not os.getenv("GEMINI_API_KEY" if _provider() == "gemini" else "OPENAI_API_KEY"):
                raise RuntimeError("The selected provider's API key is required for single-agent evaluation")
            prompt = {"question": question, "site": case["site"], "period": [case["start"], case["end"]],
                      **model_context(report["evidence"])}
            draft = _llm("single_agent_baseline", prompt, PROPOSAL_SCHEMA)
            usage = draft.pop("_usage", {})
            report.update(draft)
            report["claim_evidence"] = {claim: canonical_claims[claim] for claim in draft["claims"]
                                        if claim in canonical_claims}
            report["revised"] = False
            report["metrics"] = {"calls": 1, "prompt_bytes": prompt_bytes(prompt), **usage,
                "model": _model_name(), "provider": _provider()}
        report["metrics"]["latency_ms"] = round((time.perf_counter() - started) * 1000, 1)
        checks = score_report(report, case, canonical_claims)
        if suite in ("noaa", "reefs"):
            checks.update(score_noaa_reference(report, case))
        results.append({"id": case["id"], "dataset": case["dataset"],
                        **checks, "passed": all(checks.values()),
                        "claim_evidence": report["claim_evidence"],
                        "guardrail_status": None if single_agent else report["guardrail_status"],
                        "revised": report["revised"], **report["metrics"],
                        "answer": {key: report[key] for key in ("risk", "summary", "claims", "limitations")}})
    count = len(results)
    return {"mode": "single-agent-llm" if single_agent else "collaborative-llm" if use_llm else "deterministic",
            "suite": suite, "cases": count,
            "passed_cases": sum(r["passed"] for r in results),
            "risk_accuracy": sum(r["risk_correct"] for r in results) / count,
            "claim_support_rate": sum(r["claims_supported"] for r in results) / count,
            "finding_completeness_rate": sum(r["findings_complete"] for r in results) / count,
            "observation_accuracy": sum(r["observation_correct"] for r in results) / count,
            "abstention_accuracy": sum(r["abstention_correct"] for r in results) / count,
            "critic_challenges": sum(r["revised"] for r in results),
            "fallback_cases": sum(r["guardrail_status"] == "fallback" for r in results),
            "total_prompt_bytes": sum(r["prompt_bytes"] for r in results),
            "total_calls": sum(r["calls"] for r in results),
            "total_input_tokens": sum(r["input_tokens"] for r in results),
            "total_output_tokens": sum(r["output_tokens"] for r in results),
            "mean_latency_ms": round(sum(r["latency_ms"] for r in results) / count, 1),
            "details": results}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--llm", action="store_true")
    modes.add_argument("--single-agent", action="store_true", help="One LLM call on the same case evidence without specialist claims or critic")
    parser.add_argument("--suite", choices=("baseline", "noaa", "reefs", "guardrails"), default="baseline")
    parser.add_argument("--check", action="store_true", help="Exit nonzero if any case fails")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.suite == "guardrails":
        if args.llm or args.single_agent:
            parser.error("The guardrails suite uses simulated model responses and requires no API key")
        from evaluation.guardrail_cases import evaluate_guardrails
        result = evaluate_guardrails()
    else:
        result = evaluate(args.llm, args.single_agent, args.suite)
    rendered = json.dumps(result, indent=2)
    if args.output:
        args.output.write_text(rendered + "\n", encoding="utf-8")
    print(rendered)
    if args.check and result["passed_cases"] != result["cases"]:
        raise SystemExit(1)
