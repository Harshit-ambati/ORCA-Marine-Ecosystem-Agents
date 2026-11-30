"""Checks for the structured part of a draft, before public report rendering."""

PROPOSAL_FIELDS = {"summary", "risk", "claims", "limitations"}


def proposal_issues(candidate, risk, claim_evidence, limitations):
    if not isinstance(candidate, dict) or candidate.keys() != PROPOSAL_FIELDS:
        return ["Invalid report structure."]
    if not isinstance(candidate["summary"], str) or not 0 < len(candidate["summary"].strip()) <= 2000:
        return ["Invalid draft summary."]
    for field in ("claims", "limitations"):
        values = candidate[field]
        if (not isinstance(values, list) or
                any(not isinstance(value, str) for value in values)):
            return ["Invalid claims or limitations structure."]

    issues = []
    if candidate["risk"] != risk:
        issues.append("Risk differs from the computed teaching category.")
    claims = set(candidate["claims"])
    if claims - claim_evidence.keys():
        issues.append("A claim has no matching verified finding.")
    if claim_evidence.keys() - claims:
        issues.append("A verified finding was omitted.")
    if len(claims) != len(candidate["claims"]):
        issues.append("A finding was repeated.")
    if sorted(candidate["limitations"]) != sorted(limitations):
        issues.append("Limitations differ from the verified limitations.")
    return issues
