"""Ensure the browser stream reflects completed graph steps and a reviewed report."""
import json
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from orca.api import app
from orca.api import SAMPLE
from orca.graph import graph_events


class StreamTests(unittest.TestCase):
    def test_unrelated_question_is_rejected_before_starting_any_run(self):
        request = {"dataset_id": "sample", "site": "Example Reef A",
                   "start": "2026-06-01", "end": "2026-07-15"}
        with patch.dict("os.environ", {"ORCA_PROVIDER": "gemini", "GEMINI_API_KEY": ""}), \
             patch("orca.workflow._llm") as model, patch("orca.api.store") as store, TestClient(app) as client:
            for question in ("Who won the 2018 FIFA World Cup?", "What temperature should I bake bread at?",
                             "What is the alert code on my washing machine?",
                             "What is the population of fish on this reef?"):
                for path in ("/api/investigate", "/api/investigate/stream", "/api/runs"):
                    for use_llm in (False, True):
                        with self.subTest(question=question, path=path, use_llm=use_llm):
                            response = client.post(path, json={**request, "question": question, "use_llm": use_llm})
                            self.assertEqual(response.status_code, 400)
                            self.assertIn("Ask about coral heat stress", response.json()["detail"])
            model.assert_not_called()
            store.save_report.assert_not_called()
            store.enqueue.assert_not_called()

    def test_quota_error_is_clear_in_stream_and_standard_endpoint(self):
        class ProviderQuotaError(Exception):
            code = 429

        def quota_at_coordinator(*_):
            raise ProviderQuotaError("429 RESOURCE_EXHAUSTED: sensitive provider response")

        request = {"dataset_id": "sample", "site": "Example Reef A",
                   "start": "2026-06-01", "end": "2026-07-15",
                   "question": "Was bleaching observed?", "use_llm": True}
        with patch.dict("os.environ", {"ORCA_PROVIDER": "gemini", "GEMINI_API_KEY": "test-key"}), \
             patch("orca.workflow._llm", side_effect=quota_at_coordinator), TestClient(app) as client:
            streamed = client.post("/api/investigate/stream", json=request)
            standard = client.post("/api/investigate", json=request)
        events = [json.loads(line) for line in streamed.text.splitlines()]
        self.assertEqual(streamed.status_code, 200)
        self.assertEqual([event["type"] for event in events], ["progress", "error"])
        self.assertIn("quota or rate limit reached (429)", events[-1]["message"])
        self.assertNotIn("sensitive provider response", streamed.text)
        self.assertEqual(standard.status_code, 400)
        self.assertIn("quota or rate limit reached (429)", standard.json()["detail"])

    def test_quota_at_specialist_is_not_silently_reported_as_success(self):
        class ProviderQuotaError(Exception):
            code = 429

        def model(role, *_):
            if role == "coordinator":
                return {"tasks": ["ocean"]}
            raise ProviderQuotaError("429 RESOURCE_EXHAUSTED")

        with patch("orca.workflow._llm", side_effect=model):
            with self.assertRaisesRegex(ValueError, "quota or rate limit reached \\(429\\)"):
                list(graph_events(SAMPLE, "Example Reef A", "2026-06-01", "2026-07-15",
                                  "How did heat stress change?", True))

    def test_progress_precedes_final_report(self):
        request = {"dataset_id": "sample", "site": "Example Reef A",
                   "start": "2026-06-01", "end": "2026-07-15",
                   "question": "Was bleaching observed?", "use_llm": False}
        with TestClient(app) as client:
            response = client.post("/api/investigate/stream", json=request)
        self.assertEqual(response.status_code, 200)
        self.assertIn("application/x-ndjson", response.headers["content-type"])
        events = [json.loads(line) for line in response.text.splitlines()]
        self.assertEqual([event["type"] for event in events].count("result"), 1)
        self.assertEqual(events[-1]["type"], "result")
        steps = [event["step"] for event in events if event["type"] == "progress"]
        self.assertEqual(steps[:3], ["collect", "coordinator", "dispatch"])
        self.assertIn("critic", steps)
        self.assertEqual(steps[-1], "publish")
        self.assertEqual(events[-1]["report"]["plan"], ["ocean", "biodiversity"])
        self.assertEqual(events[-1]["report"]["risk"], "high")
        self.assertNotIn("proposal", json.dumps(events[:-1]).lower())

    def test_unreviewed_draft_is_not_streamed(self):
        calls = 0

        def mock_llm(role, prompt, _schema):
            nonlocal calls
            if role == "coordinator":
                return {"tasks": ["ocean", "biodiversity"]}
            if role in ("ocean", "biodiversity"):
                return {"selected_claims": [], "request_source_review": False}
            if role == "critic":
                return {"approved": True, "feedback": "OK"}
            calls += 1
            return {"summary": "Confirmed bleaching occurred." if calls == 1 else "Heat stress was high.",
                    "risk": "low" if calls == 1 else "high", "claims": prompt["allowed_claims"], "limitations": [
                        "No direct bleaching observations are available for this selection.",
                        "The selected dataset is synthetic demonstration data, not a real reef assessment."]}

        with patch("orca.workflow._llm", side_effect=mock_llm):
            events = list(graph_events(SAMPLE, "Example Reef A", "2026-06-01", "2026-07-15",
                                       "Was bleaching observed?", True))
        self.assertEqual(events[-1]["report"]["guardrail_status"], "revised")
        self.assertNotIn("Confirmed bleaching occurred", json.dumps(events))


if __name__ == "__main__":
    unittest.main()
