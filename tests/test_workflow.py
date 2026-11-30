import unittest
from pathlib import Path
from unittest.mock import patch

from orca.workflow import DataError, _task_plan, investigate, load_csv, parse_csv

SAMPLE = load_csv(Path(__file__).resolve().parents[1] / "data" / "sample.csv")


class WorkflowTests(unittest.TestCase):
    def test_missing_observations_are_not_confirmed_bleaching(self):
        result = investigate(SAMPLE, "Example Reef A", "2026-06-01", "2026-07-15", "Is bleaching proven?")
        self.assertEqual(result["risk"], "high")
        self.assertFalse(any("bleaching was recorded" in c.lower() for c in result["claims"]))
        self.assertTrue(any("No direct bleaching" in x for x in result["limitations"]))

    def test_positive_observation_is_supported(self):
        result = investigate(SAMPLE, "Example Reef C", "2026-06-01", "2026-07-01", "What happened?")
        self.assertEqual(result["risk"], "moderate")
        self.assertTrue(any("Bleaching was recorded" in c for c in result["claims"]))

    def test_out_of_range_abstains(self):
        result = investigate(SAMPLE, "Example Reef A", "2025-01-01", "2025-01-31", "What happened?")
        self.assertEqual(result["risk"], "unknown")
        self.assertFalse(result["evidence"])

    def test_invalid_csv_rejected(self):
        with self.assertRaises(DataError):
            parse_csv(b"site,date\nreef,2026-01-01\n")

    def test_no_dhw_abstains(self):
        csv_data = ("site,date,sea_surface_temp_c,temp_anomaly_c,dhw_c_weeks,bleaching_observed,source\n"
                    "Reef,2026-01-01,29,,,,Field notes\n")
        rows = parse_csv(csv_data.encode())
        result = investigate(rows, "Reef", "2026-01-01", "2026-01-01", "Risk?")
        self.assertEqual(result["risk"], "unknown")

    def test_question_routes_distinct_specialists(self):
        self.assertEqual(_task_plan("How did thermal stress change?", False), ["ocean"])
        self.assertEqual(_task_plan("Was bleaching observed?", False), ["ocean", "biodiversity"])
        self.assertEqual(_task_plan("Check source coverage", False), ["ocean", "provenance"])
        report = investigate(SAMPLE, "Example Reef A", "2026-06-01", "2026-07-15", "Is bleaching observed?")
        self.assertEqual(report["orchestration"], "langgraph")
        self.assertEqual(report["plan"], ["ocean", "biodiversity"])
        self.assertEqual({o["task"] for o in report["specialist_outputs"]}, set(report["plan"]))
        self.assertTrue(all(set(o["evidence_ids"]) <= {r["id"] for r in report["evidence"]}
                            for o in report["specialist_outputs"]))
        narrow = investigate(SAMPLE, "Example Reef A", "2026-06-01", "2026-07-15", "How did thermal stress change?")
        self.assertEqual(narrow["plan"], ["ocean"])
        self.assertFalse(any(step["agent"] == "Biodiversity Agent" for step in narrow["trace"]))

    def test_critic_rejects_unobserved_bleaching_claim(self):
        draft = {"summary": "Confirmed bleaching occurred at Example Reef A.",
                 "risk": "high", "claims": ["Bleaching was observed."],
                 "limitations": ["No direct bleaching observations are available for this selection.",
                                 "The selected dataset is synthetic demonstration data, not a real reef assessment."]}
        def fake_turn(role, prompt, _schema):
            if role == "coordinator":
                return {"tasks": ["ocean", "biodiversity"]}
            if role in ("ocean", "biodiversity", "provenance"):
                return {"selected_claims": [], "request_source_review": False}
            if role == "critic":
                return {"approved": True, "feedback": "Looks good"}
            return draft

        with patch.dict("os.environ", {"ORCA_PROVIDER": "gemini", "GEMINI_API_KEY": "test-key"}), \
             patch("orca.workflow._llm", side_effect=fake_turn):
            result = investigate(SAMPLE, "Example Reef A", "2026-06-01", "2026-07-15", "Is bleaching confirmed?", True)
        self.assertTrue(result["revised"])
        self.assertNotIn("confirmed bleaching", result["summary"].lower())
        self.assertTrue(any(step["action"] == "challenge" for step in result["trace"]))

    def test_specialist_requests_source_review(self):
        def fake_turn(role, prompt, _schema):
            if role == "coordinator":
                return {"tasks": ["ocean"]}
            if role in ("ocean", "provenance"):
                return {"selected_claims": [], "request_source_review": role == "ocean"}
            if role == "critic":
                return {"approved": True, "feedback": "OK"}
            return {"summary": "Heat stress is high.", "risk": "high", "claims": prompt["allowed_claims"],
                    "limitations": ["No direct bleaching observations are available for this selection.",
                                    "The selected dataset is synthetic demonstration data, not a real reef assessment."]}

        with patch.dict("os.environ", {"ORCA_PROVIDER": "gemini", "GEMINI_API_KEY": "test-key"}), \
             patch("orca.workflow._llm", side_effect=fake_turn):
            result = investigate(SAMPLE, "Example Reef A", "2026-06-01", "2026-07-15", "How did thermal stress change?", True)
        self.assertEqual(result["plan"], ["ocean", "provenance"])
        self.assertTrue(any(item["action"] == "follow-up" for item in result["trace"]))

    def test_graph_runs_one_critic_revision(self):
        reasoner_calls = []

        def fake_turn(role, prompt, _schema):
            if role == "coordinator":
                return {"tasks": ["ocean"]}
            if role in ("ocean", "biodiversity", "provenance"):
                return {"selected_claims": [], "request_source_review": False}
            if role == "critic":
                return {"approved": True, "feedback": "OK"}
            reasoner_calls.append(role)
            return {"summary": "Confirmed bleaching occurred." if len(reasoner_calls) == 1 else "Heat stress was high.",
                    "risk": "low" if len(reasoner_calls) == 1 else "high",
                    "claims": prompt["allowed_claims"], "limitations": [
                        "No direct bleaching observations are available for this selection.",
                        "The selected dataset is synthetic demonstration data, not a real reef assessment."]}

        with patch.dict("os.environ", {"ORCA_PROVIDER": "gemini", "GEMINI_API_KEY": "test-key"}), \
             patch("orca.workflow._llm", side_effect=fake_turn):
            result = investigate(SAMPLE, "Example Reef A", "2026-06-01", "2026-07-15", "How did thermal stress change?", True)
        self.assertEqual(reasoner_calls, ["reasoner", "reasoner"])
        self.assertEqual(result["summary"], "The selected records indicate high heat-stress category at Example Reef A.")
        self.assertEqual(result["guardrail_status"], "revised")
        self.assertEqual(sum(step["action"] == "revise" for step in result["trace"]), 1)


if __name__ == "__main__":
    unittest.main()
