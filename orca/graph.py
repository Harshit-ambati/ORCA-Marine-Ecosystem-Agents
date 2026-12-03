"""Explicit LangGraph orchestration for an evidence-bound ORCA investigation."""
from __future__ import annotations

import time
from datetime import date
from typing import Any, TypedDict

# pyrefly: ignore[missing-import]
from langgraph.graph import END, START, StateGraph

from . import workflow
from .evidence import model_context, prompt_bytes
from .guardrails import proposal_issues


class InvestigationState(TypedDict, total=False):
    rows: list[dict[str, Any]]
    site: str
    start: str
    end: str
    question: str
    chosen: list[dict[str, Any]]
    evidence: list[dict[str, Any]]
    model_evidence: dict[str, Any]
    risk: str
    limitations: list[str]
    claim_evidence: dict[str, list[str]]
    plan: list[str]
    task_index: int
    requested_review: bool
    specialist_outputs: list[dict[str, Any]]
    proposal: dict[str, Any]
    feedback: list[str]
    revised: bool
    guardrail_status: str
    trace: list[dict[str, Any]]


def _emit(state: InvestigationState, agent: str, action: str, detail: str,
          evidence: list[str] | None = None) -> list[dict[str, Any]]:
    trace = list(state["trace"])
    trace.append({"step": len(trace) + 1, "agent": agent, "action": action,
                  "detail": detail, "evidence": evidence or []})
    return trace


def _validate(state: InvestigationState, candidate: dict[str, Any]) -> list[str]:
    return proposal_issues(candidate, state["risk"], state["claim_evidence"], state["limitations"])


def _provider_failure(stage: str, exc: Exception) -> workflow.DataError:
    """Translate provider failures without exposing provider response or credentials."""
    code = getattr(exc, "code", getattr(exc, "status_code", None))
    detail = str(exc)
    provider = workflow._provider().capitalize()
    if code == 429 or "RESOURCE_EXHAUSTED" in detail or "RateLimitError" == type(exc).__name__:
        return workflow.DataError(
            f"{provider} quota or rate limit reached (429). Check this project's API usage and rate limits; "
            "retry when quota is available, or run without LLM reasoning for now.")
    if "API_KEY_INVALID" in detail or "API key not valid" in detail:
        return workflow.DataError("Gemini rejected the API key. Set a valid GEMINI_API_KEY in .env and restart the server.")
    if "CERTIFICATE_VERIFY_FAILED" in detail:
        return workflow.DataError("The Gemini connection certificate could not be verified. Check the trusted CA certificates on this computer.")
    return workflow.DataError(f"LLM {stage} failed: {type(exc).__name__}. Check model access and connectivity.")


def _is_quota_error(exc: Exception) -> bool:
    return (getattr(exc, "code", getattr(exc, "status_code", None)) == 429
            or "RESOURCE_EXHAUSTED" in str(exc) or type(exc).__name__ == "RateLimitError")


def build_graph(use_llm: bool, turn):
    """Create one run's bounded graph; `turn` tracks provider usage."""
    def collect(state: InvestigationState):
        chosen = sorted((r for r in state["rows"] if r["site"] == state["site"]
                         and state["start"] <= r["date"] <= state["end"]), key=lambda r: r["date"])
        if not chosen:
            return {"chosen": [], "evidence": [], "risk": "unknown", "claim_evidence": {},
                    "limitations": ["No matching measurements or observations."], "plan": [],
                    "specialist_outputs": [], "revised": False}
        evidence = [{key: row.get(key) for key in ("id", "date", "source", "sea_surface_temp_c",
                    "temp_anomaly_c", "dhw_c_weeks", "bleaching_observed", "baa_7d_max", "hotspot_c", "record_type")}
                    for row in chosen]
        dhw_rows = [r for r in chosen if r["dhw_c_weeks"] is not None]
        peak = max(dhw_rows, key=lambda r: r["dhw_c_weeks"]) if dhw_rows else None
        observed = [r for r in chosen if r["bleaching_observed"] is not None]
        positives = [r for r in observed if r["bleaching_observed"]]
        risk = workflow._risk(peak["dhw_c_weeks"] if peak else None)
        limitations = []
        if not observed:
            limitations.append("No direct bleaching observations are available for this selection.")
        if any(r["dhw_c_weeks"] is None and r.get("record_type") != "field" for r in chosen):
            limitations.append("Some rows lack a DHW measurement.")
        if any(r["source"].lower().startswith("synthetic") for r in chosen):
            limitations.append("The selected dataset is synthetic demonstration data, not a real reef assessment.")
        if any(r.get("baa_7d_max") is not None and r.get("record_type") != "satellite_pixel" for r in chosen):
            limitations.append("NOAA virtual station values summarize a region; satellite heat stress does not establish observed bleaching.")
        if any(r.get("record_type") == "satellite_pixel" for r in chosen):
            limitations.append("The NOAA 5 km satellite pixel represents an area around the reef. Field observations describe the surveyed site and dates.")
        if not peak:
            limitations.append("No DHW measurement is available; heat-stress risk is unknown.")
        claims = {}
        if peak:
            claims[f"Peak DHW was {peak['dhw_c_weeks']} °C-weeks on {peak['date']}."] = [peak["id"]]
        if positives:
            dates = sorted({r["date"] for r in positives})
            detail = ", ".join(dates) if len(dates) <= 12 else f"{len(dates)} dates from {dates[0]} to {dates[-1]}"
            claims[f"Bleaching was recorded on {detail}."] = [r["id"] for r in positives]
        alerts = [r for r in chosen if r.get("baa_7d_max") is not None]
        if alerts:
            top = max(alerts, key=lambda r: r["baa_7d_max"])
            claims[f"NOAA seven-day maximum alert code reached {top['baa_7d_max']} on {top['date']}."] = [top["id"]]
        return {"chosen": chosen, "evidence": evidence, "risk": risk,
                "model_evidence": model_context(evidence) if use_llm else {},
                "limitations": limitations, "claim_evidence": claims}

    def abstain(state: InvestigationState):
        trace = _emit(state, "Coordinator", "plan", f"Investigate {state['site']} from {state['start']} to {state['end']}; no matching records.")
        trace = _emit({"trace": trace}, "Ocean Data Agent", "retrieve", "No records match this site and period.")
        trace = _emit({"trace": trace}, "Critic Agent", "abstain", "Insufficient evidence for a risk conclusion.")
        return {"trace": trace, "guardrail_status": "abstained", "proposal": {"risk": "unknown",
                "summary": "Insufficient data for this site and period.", "claims": [],
                "limitations": state["limitations"]}}

    def coordinator(state: InvestigationState):
        defaults = workflow._task_plan(state["question"],
                                       any(r.get("baa_7d_max") is not None for r in state["chosen"]))
        tasks = list(defaults)
        if use_llm:
            try:
                requested = turn("coordinator", {"question": state["question"], "site": state["site"],
                    "available_tasks": ["ocean", "biodiversity", "provenance"],
                    "required_tasks": defaults, "record_count": len(state["chosen"])}, workflow.PLAN_SCHEMA)["tasks"]
                if not isinstance(requested, list) or not all(t in ("ocean", "biodiversity", "provenance") for t in requested):
                    raise ValueError("Invalid coordinator tasks")
                tasks = list(dict.fromkeys([*defaults, *requested]))
            except Exception as exc:
                raise _provider_failure("coordination", exc) from exc
        return {"plan": tasks, "task_index": 0, "requested_review": False,
                "specialist_outputs": [], "trace": _emit(state, "Coordinator", "assign",
                f"Selected tasks for this question: {', '.join(tasks)}.")}

    def specialist(state: InvestigationState, task: str):
        chosen = state["chosen"]
        allowed = list(state["claim_evidence"])
        if task == "ocean":
            measured = [r for r in chosen if r["dhw_c_weeks"] is not None]
            peak = max(measured, key=lambda r: r["dhw_c_weeks"]) if measured else None
            anomalies = [r for r in chosen if r.get("temp_anomaly_c") is not None]
            anomaly_detail = (f"Anomaly: {anomalies[0]['temp_anomaly_c']} °C on {anomalies[0]['date']} "
                              f"to {anomalies[-1]['temp_anomaly_c']} °C on {anomalies[-1]['date']} "
                              f"({len(anomalies)} measured rows).") if anomalies else "No anomaly measurements."
            summary = (f"DHW measured in {len(measured)} of {len(chosen)} rows; "
                       f"peak: {peak['dhw_c_weeks'] if peak else 'missing'} °C-weeks. {anomaly_detail}")
            ids = [r["id"] for r in measured]
            candidates = [c for c in allowed if c.startswith(("Peak DHW", "NOAA seven-day"))]
            agent = "Ocean Data Agent"
        elif task == "biodiversity":
            observed = [r for r in chosen if r["bleaching_observed"] is not None]
            positives = [r for r in observed if r["bleaching_observed"]]
            summary = (f"Checked {len(chosen)} rows: {len(positives)} positive observations, "
                       f"{len(observed) - len(positives)} negative observations, "
                       f"{len(chosen) - len(observed)} unrecorded; unrecorded remains unknown.")
            ids = [r["id"] for r in observed]
            candidates = [c for c in allowed if c.startswith("Bleaching was recorded")]
            agent = "Biodiversity Agent"
        else:
            span = (date.fromisoformat(state["end"]) - date.fromisoformat(state["start"])).days + 1
            summary = (f"Checked {len(chosen)} rows from {len({r['source'] for r in chosen})} source(s), "
                       f"with records from {chosen[0]['date']} to {chosen[-1]['date']}. "
                       f"{span - len({r['date'] for r in chosen})} date(s) in the requested period have no record.")
            ids = [r["id"] for r in chosen]
            candidates = []
            agent = "Provenance Agent"
        selected, follow_up = candidates, False
        trace = state["trace"]
        if use_llm:
            try:
                decision = turn(task, {"question": state["question"], "assigned_task": task,
                    "verified_summary": summary, "candidate_claims": candidates,
                    **state["model_evidence"], "limitations": state["limitations"]}, workflow.SPECIALIST_SCHEMA)
                if not isinstance(decision["selected_claims"], list) or not isinstance(decision["request_source_review"], bool):
                    raise ValueError("Invalid specialist decision")
                if any(claim not in candidates for claim in decision["selected_claims"]):
                    raise ValueError("Specialist selected an unsupported claim")
                selected = list(dict.fromkeys(decision["selected_claims"]))
                follow_up = decision["request_source_review"]
            except Exception as exc:
                if _is_quota_error(exc):
                    raise _provider_failure("specialist analysis", exc) from exc
                trace = _emit(state, agent, "fallback", "Specialist decision unavailable; used verified measurements.", ids)
        output = {"agent": agent, "task": task, "summary": summary,
                  "evidence_ids": ids, "selected_claims": selected}
        return {"specialist_outputs": [*state["specialist_outputs"], output],
                "requested_review": state["requested_review"] or follow_up,
                "task_index": state["task_index"] + 1,
                "trace": _emit({"trace": trace}, agent, "analyze" if task == "ocean" else "review", summary, ids)}

    def dispatch(state: InvestigationState):
        if state["task_index"] == len(state["plan"]) and state["requested_review"] and "provenance" not in state["plan"]:
            return {"plan": [*state["plan"], "provenance"],
                    "trace": _emit(state, "Coordinator", "follow-up",
                    "A specialist requested a source review; assigned the Provenance Agent.")}
        return {}

    def next_task(state: InvestigationState):
        return state["plan"][state["task_index"]] if state["task_index"] < len(state["plan"]) else "reasoner"

    def reasoning_context(state: InvestigationState):
        outputs = [{key: value for key, value in item.items() if key != "evidence_ids"}
                   for item in state["specialist_outputs"]]
        return {"question": state["question"], "site": state["site"],
                "period": [state["start"], state["end"]], "risk": state["risk"],
                "allowed_claims": list(state["claim_evidence"]), "required_limitations": state["limitations"],
                **state["model_evidence"], "specialist_outputs": outputs}

    def verified_fallback(state: InvestigationState):
        peak = any(r["dhw_c_weeks"] is not None for r in state["chosen"])
        return {"summary": (f"The selected records indicate {state['risk']} heat-stress category at {state['site']}."
                            if peak else f"Heat-stress category at {state['site']} cannot be determined."),
                "risk": state["risk"], "claims": list(state["claim_evidence"]),
                "limitations": state["limitations"]}

    def reasoner(state: InvestigationState):
        proposal = verified_fallback(state)
        if use_llm:
            try:
                proposal = turn("reasoner", reasoning_context(state), workflow.PROPOSAL_SCHEMA)
            except Exception as exc:
                raise _provider_failure("reasoning", exc) from exc
        return {"proposal": proposal, "trace": _emit(state, "Reasoning Agent", "propose",
                "Draft submitted for evidence review.", [r["id"] for r in state["chosen"]])}

    def critic(state: InvestigationState):
        feedback = _validate(state, state["proposal"])
        if use_llm and not feedback:
            try:
                review = turn("critic", {"context": reasoning_context(state),
                                        "proposal": state["proposal"]}, workflow.CRITIQUE_SCHEMA)
                if (not isinstance(review, dict) or review.keys() != {"approved", "feedback"} or
                        type(review["approved"]) is not bool or not isinstance(review["feedback"], str)):
                    feedback.append("The LLM critic returned an invalid review.")
                elif not review["approved"]:
                    feedback.append("The LLM critic requested an evidence review.")
            except Exception as exc:
                if _is_quota_error(exc):
                    raise _provider_failure("critique", exc) from exc
                feedback.append(f"LLM critic unavailable ({type(exc).__name__}).")
        revised = bool(feedback)
        return {"feedback": feedback, "revised": revised, "guardrail_status": "passed",
                "trace": _emit(state, "Critic Agent",
                "challenge" if revised else "approve", " ".join(feedback) if revised else "Evidence checks passed.")}

    def revise(state: InvestigationState):
        proposal = verified_fallback(state)
        status = "fallback"
        message = "Used verified baseline after the critique."
        if use_llm:
            try:
                candidate = turn("reasoner", {**reasoning_context(state), "feedback": state["feedback"],
                    "instruction": "Revise once using only allowed claims and required limitations."}, workflow.PROPOSAL_SCHEMA)
                if not _validate(state, candidate):
                    proposal = candidate
                    status = "revised"
                    message = "Accepted one revised proposal after evidence checks."
                else:
                    message = "Revision failed evidence checks; used verified baseline."
            except Exception as exc:
                if _is_quota_error(exc):
                    raise _provider_failure("revision", exc) from exc
                message = "Revision unavailable; used verified baseline."
        return {"proposal": proposal, "guardrail_status": status,
                "trace": _emit(state, "Coordinator", "revise", message)}

    def publish(state: InvestigationState):
        verified = verified_fallback(state)
        candidate = state["proposal"]
        # Free-form drafts can contradict their citations. Only publish generated
        # text from trusted templates, verified facts and matched record IDs.
        proposal = dict(verified)
        status = state["guardrail_status"]
        if _validate(state, candidate):
            status = "fallback"
        else:
            proposal["claims"] = candidate["claims"]
        return {"proposal": proposal, "guardrail_status": status,
                "trace": _emit(state, "Report Agent", "publish", proposal["summary"])}

    graph = StateGraph(InvestigationState)
    graph.add_node("collect", collect)
    graph.add_node("abstain", abstain)
    graph.add_node("coordinator", coordinator)
    graph.add_node("dispatch", dispatch)
    for task in ("ocean", "biodiversity", "provenance"):
        graph.add_node(task, lambda state, task=task: specialist(state, task))
    graph.add_node("reasoner", reasoner)
    graph.add_node("critic", critic)
    graph.add_node("revise", revise)
    graph.add_node("publish", publish)
    graph.add_edge(START, "collect")
    graph.add_conditional_edges("collect", lambda state: "coordinator" if state["chosen"] else "abstain")
    graph.add_edge("abstain", END)
    graph.add_edge("coordinator", "dispatch")
    graph.add_conditional_edges("dispatch", next_task, {
        "ocean": "ocean", "biodiversity": "biodiversity", "provenance": "provenance", "reasoner": "reasoner"})
    for task in ("ocean", "biodiversity", "provenance"):
        graph.add_edge(task, "dispatch")
    graph.add_edge("reasoner", "critic")
    graph.add_conditional_edges("critic", lambda state: "revise" if state["revised"] else "publish")
    graph.add_edge("revise", "publish")
    graph.add_edge("publish", END)
    return graph.compile()


def _progress(node: str, changes: dict[str, Any], state: InvestigationState) -> dict[str, str] | None:
    """Public activity labels; unpublished model drafts never enter the progress stream."""
    if node == "collect":
        return {"agent": "Evidence intake", "detail": f"Selected {len(state['chosen'])} matching records."}
    if node == "coordinator":
        return {"agent": "Coordinator", "detail": f"Assigned: {', '.join(state['plan'])}."}
    if node == "dispatch":
        if changes.get("plan"):
            return {"agent": "Coordinator", "detail": "Assigned a requested source review."}
        task = state["plan"][state["task_index"]] if state["task_index"] < len(state["plan"]) else "reasoning"
        return {"agent": "Coordinator", "detail": f"Handing off to {task} agent."}
    if node in ("ocean", "biodiversity", "provenance"):
        output = state["specialist_outputs"][-1]
        return {"agent": output["agent"], "detail": output["summary"]}
    if node == "reasoner":
        return {"agent": "Reasoning Agent", "detail": "Draft prepared; sending it for independent evidence review."}
    if node == "critic":
        return {"agent": "Critic Agent", "detail": "Revision requested after evidence checks." if state["revised"]
                else "Evidence checks passed."}
    if node == "revise":
        return {"agent": "Coordinator", "detail": "One revision checked; preparing the reviewed report."}
    if node == "abstain":
        return {"agent": "Critic Agent", "detail": "No matching records; report will abstain."}
    if node == "publish":
        return {"agent": "Report Agent", "detail": "Reviewed report ready."}
    return None


def graph_events(rows: list[dict[str, Any]], site: str, start: str, end: str,
                 question: str, use_llm: bool):
    """Yield completed graph steps followed by exactly one final report."""
    started = time.perf_counter()
    usage = {"calls": 0, "input_tokens": 0, "output_tokens": 0, "prompt_bytes": 0}

    def turn(role, prompt, schema):
        result = workflow._llm(role, prompt, schema)
        usage["calls"] += 1
        usage["prompt_bytes"] += prompt_bytes(prompt)
        if not isinstance(result, dict):
            return result
        tokens = result.get("_usage", {})
        for key in ("input_tokens", "output_tokens"):
            usage[key] += tokens.get(key, 0)
        return {key: value for key, value in result.items() if key != "_usage"}

    state: InvestigationState = {"rows": rows, "site": site,
        "start": date.fromisoformat(start).isoformat(), "end": date.fromisoformat(end).isoformat(),
        "question": question, "trace": []}
    for update in build_graph(use_llm, turn).stream(state, stream_mode="updates"):
        for node, changes in update.items():
            changes = changes or {}
            state.update(changes)
            progress = _progress(node, changes, state)
            if progress:
                yield {"type": "progress", "step": node, **progress}
    proposal = state["proposal"]
    result = {"mode": "llm" if use_llm else "demo", "site": site, **proposal,
            "period": {"start": state["start"], "end": state["end"]}, "question": question,
            "evidence": state["evidence"], "trace": state["trace"],
            "revised": state["revised"], "guardrail_status": state["guardrail_status"],
            "claim_evidence": {claim: state["claim_evidence"][claim] for claim in proposal["claims"]},
            "plan": state["plan"], "specialist_outputs": state["specialist_outputs"],
            "orchestration": "langgraph", "metrics": {**usage,
                "latency_ms": round((time.perf_counter() - started) * 1000, 1),
                "model": workflow._model_name() if use_llm else None,
                "provider": workflow._provider() if use_llm else None}}
    yield {"type": "result", "report": result}


def run_graph(rows: list[dict[str, Any]], site: str, start: str, end: str,
              question: str, use_llm: bool) -> dict[str, Any]:
    for event in graph_events(rows, site, start, end, question, use_llm):
        if event["type"] == "result":
            return event["report"]
    raise RuntimeError("Investigation finished without a report")
